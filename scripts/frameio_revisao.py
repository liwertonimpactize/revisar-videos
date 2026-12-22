"""Frame.io para a revisão de vídeos. Usa o login de ~/.frameio-cli (fio.py).

  uv run --directory C:/Users/SEU_USUARIO/.frameio-cli python <este arquivo> listar <url-ou-id>
  ... baixar <url-ou-id> --saida PASTA [--so REGEX] [--com-4x5]
  ... comentarios <url-ou-id>
  ... postar AJUSTES.json            (só mostra o que seria postado)
  ... postar AJUSTES.json --so H1-01,CORPO-02 --postar   (publica; só depois do ok do Liwerton para aquele vídeo)

AJUSTES.json: [{"id": "H1-01", "gravidade": "GRAVE", "tipo": "legenda", "file_id": "...", "arquivo": "X_H1_9x16.mp4", "quadro": 426, "pt": "...", "en": "..."}]
O comentário sai com a gravidade na frente ("GRAVE: ...") e o JSON guarda o id do que foi postado, para o placar.py.
"anexo": "PROVAS_V1/x.jpg" sobe a imagem junto do comentário.
Nunca imprime token nem link de download.
"""
import argparse, datetime, json, mimetypes, re, sys, time, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path.home() / ".frameio-cli"))
import fio
from placar import TIPOS, atualizar

sys.stdout.reconfigure(encoding="utf-8")
cli, acc = fio.cliente()


GRAVIDADE = {"GRAVE": "CRITICAL", "MODERADA": "MODERATE", "BAIXO": "MINOR"}   # português: inglês
VIDEOS = Path.home() / "Desktop/Revisão/VIDEOS"


def gravar(p, L):
    Path(p).write_text(json.dumps(L, indent=1, ensure_ascii=False), encoding="utf-8")


def api(fn):
    """o Frame.io limita a velocidade: espera e tenta de novo"""
    for k in range(6):
        try:
            return fn()
        except Exception as e:
            if type(e).__name__ != "TooManyRequestsError" or k == 5:
                raise
            time.sleep(3 * (k + 1))


def arquivos(x):
    """(caminho, id, tamanho) de tudo que há na pasta, pilha de versões ou arquivo"""
    i = fio.pasta_id(x.split("?")[0])
    try:
        f = api(lambda: cli.folders.show(account_id=acc, folder_id=i)).data
        return list(andar(f.id, f.name))
    except Exception as e:
        if type(e).__name__ not in ("NotFoundError", "UnprocessableEntityError"):   # 422: o id não é desse tipo
            raise
    try:
        f = api(lambda: cli.files.show(account_id=acc, file_id=i)).data
        return [(f.name, f.id, f.file_size)]
    except Exception as e:
        if type(e).__name__ not in ("NotFoundError", "UnprocessableEntityError"):   # 422: o id não é desse tipo
            raise
    return pilha(i, "")


def pilha(i, p):
    return [(f"{p}{c.name}", c.id, c.file_size) for c in api(lambda: list(cli.version_stacks.children.index(account_id=acc, version_stack_id=i)))]


def andar(i, p):
    for it in api(lambda: list(cli.folders.index(account_id=acc, folder_id=i))):
        q = f"{p} > {it.name}"
        if it.type == "folder":
            yield from andar(it.id, q)
        elif it.type == "version_stack":
            yield from pilha(it.id, q + " > ")
        elif it.type == "file":
            yield q, it.id, it.file_size


def coment(i):
    return api(lambda: list(cli.comments.index(account_id=acc, file_id=i, include="owner")))


def listar(a):
    for p, i, t in arquivos(a.alvo):
        print(f"{p}  {(t or 0) / 1e6:.1f} MB  {i}  comentários: {len(coment(i))}")


def comentarios(a):
    for p, i, _ in arquivos(a.alvo):
        for c in sorted(coment(i), key=lambda c: int(c.timestamp or 0)):
            print(f"[{p} | quadro {c.timestamp} | {c.owner.name if c.owner else '?'} | {str(c.created_at)[:10]} | {'resolvido' if c.completed_at else 'aberto'}]\n{c.text}\n")


def baixar(a):
    o = Path(a.saida); o.mkdir(parents=True, exist_ok=True)
    idx = o / "arquivos.json"
    reg = json.loads(idx.read_text(encoding="utf-8")) if idx.exists() else {}
    for p, i, t in arquivos(a.alvo):
        nome = re.sub(r'[<>:"/\\|?*]', "_", p.split(" > ")[-1])
        if not nome.lower().endswith((".mp4", ".mov", ".m4v", ".webm", ".mkv")):
            continue
        if (not a.com_4x5 and re.search(r"4x5", nome, re.I)) or (a.so and not re.search(a.so, p, re.I)):
            continue
        d = o / nome
        if nome in reg and reg[nome] != i:
            sys.exit(f"{nome} já existe aqui vindo de outro arquivo do Frame.io. Use uma pasta por versão.")
        if not (d.exists() and d.stat().st_size == t):
            ml = api(lambda: cli.files.show(account_id=acc, file_id=i, include="media_links.original")).data.media_links
            tmp = d.with_name(d.name + ".parcial")
            # a CDN do Frame.io recusa (403) o User-Agent padrão do Python
            req = urllib.request.Request(ml.original.download_url, headers={"User-Agent": "frameio-cli/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r, tmp.open("wb") as f:
                while b := r.read(1 << 20):
                    f.write(b)
            if t and tmp.stat().st_size != t:
                sys.exit(f"download incompleto: {nome}")
            tmp.replace(d)
        reg[nome] = i
        idx.write_text(json.dumps(reg, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"ok {d}  ({d.stat().st_size / 1e6:.1f} MB)  {i}")


def placar():
    """o que já foi postado não se perde se o placar falhar: só avisa"""
    try:
        t, slides = atualizar()
        print(f"\n{t.split('## Por vídeo')[0]}\nplacar atualizado; slides do mês: {slides or 'nenhum ajuste no mês'}")
    except (Exception, SystemExit) as e:
        print(f"\nPLACAR NÃO ATUALIZADO: {e!r}. Corrija e rode placar.py e placar.py mes AAAA-MM.")


def anexar(c, pasta):
    """sobe a imagem de c["anexo"] (caminho a partir da pasta do JSON) no comentário já postado"""
    from frameio import AttachmentInput
    f = pasta / c["anexo"]; dados = f.read_bytes(); mt = mimetypes.guess_type(f.name)[0]
    r = api(lambda: cli.comments.create_attachment(account_id=acc, comment_id=c["postado"], data=AttachmentInput(file_size=len(dados), media_type=mt, name=f.name))).data
    n = -(-len(dados) // len(r.upload_urls))
    for k, u in enumerate(r.upload_urls):
        req = urllib.request.Request(u, data=dados[k * n:(k + 1) * n], method="PUT", headers={"Content-Type": mt, "x-amz-acl": "private"})
        urllib.request.urlopen(req, timeout=120).close()
    c["anexado"] = r.id
    print(f"    imagem anexada: {f.name}")


def postar(a):
    from frameio.comments.types.create_comment_params_data import CreateCommentParamsData
    L = todos = json.loads(Path(a.json).read_text(encoding="utf-8"))
    if a.postar and not a.so:
        sys.exit("para publicar, diga os códigos aprovados: --so H1-01,CORPO-02")
    if a.so:
        so = set(a.so.split(","))
        if falta := so - {c.get("id") for c in L}:
            sys.exit(f"código não existe no arquivo: {', '.join(sorted(falta))}")
        L = [c for c in L if c.get("id") in so]
    for n, c in enumerate(L, 1):   # valida tudo antes de publicar qualquer um
        for k in ("pt", "en"):
            if not c.get(k, "").strip() or "\n" in c[k].strip():
                sys.exit(f"comentário {n}: '{k}' precisa ser uma linha única e não vazia")
        if c.get("gravidade") not in GRAVIDADE:
            sys.exit(f"comentário {n}: 'gravidade' precisa ser GRAVE, MODERADA ou BAIXO")
        if c.get("tipo") not in TIPOS:
            sys.exit(f"comentário {n}: 'tipo' precisa ser um destes: {', '.join(TIPOS)}")
        if c.get("anexo") and not (Path(a.json).parent / c["anexo"]).is_file():
            sys.exit(f"comentário {n}: não achei a imagem {c['anexo']}")
        if not isinstance(c.get("quadro"), int) or c["quadro"] < 0:
            sys.exit(f"comentário {n}: 'quadro' precisa ser um número inteiro")
        real = api(lambda: cli.files.show(account_id=acc, file_id=c["file_id"])).data.name
        if real != c["arquivo"]:
            sys.exit(f"comentário {n}: o id é de '{real}', não de '{c['arquivo']}'")
    feitos = {i: {(str(x.timestamp), x.text): x.id for x in coment(i)} for i in {c["file_id"] for c in L}}
    for n, c in enumerate(L, 1):
        g, antigo = c["gravidade"], f"{c['pt'].strip()}\n\n{c['en'].strip()}"   # antigo: formato sem gravidade, até 22/12/2026
        t = f"{g}: {c['pt'].strip()}\n\n{GRAVIDADE[g]}: {c['en'].strip()}"
        print(f"--- {n}. {c['arquivo']} | quadro {c['quadro']}\n{t}")
        ja = next((feitos[c["file_id"]][k] for k in ((str(c["quadro"]), t), (str(c["quadro"]), antigo)) if k in feitos[c["file_id"]]), None)
        if ja:
            print("    já postado, pulei")
            if a.postar:
                c["postado"] = ja; c.setdefault("postado_em", datetime.date.today().isoformat()); gravar(a.json, todos)
        elif a.postar:
            r = api(lambda: cli.comments.create(account_id=acc, file_id=c["file_id"], data=CreateCommentParamsData(text=t, timestamp=c["quadro"]))).data
            c["postado"] = r.id; c["postado_em"] = datetime.date.today().isoformat(); gravar(a.json, todos)
            print(f"    postado: {r.id}")
            time.sleep(.3)
        if a.postar and c.get("anexo") and not c.get("anexado"):
            try:
                anexar(c, Path(a.json).parent); gravar(a.json, todos)
            except Exception as e:   # o comentário já está no ar: rodar de novo só refaz o anexo
                print(f"    IMAGEM NÃO ANEXADA: {type(e).__name__} {getattr(e, 'code', '')}")
    if a.postar:
        placar()
    else:
        print(f"\nSIMULAÇÃO: {len(L)} comentários, nada foi publicado.")


def apagar(a):
    """apaga um comentário postado por engano; só quando o Liwerton pede"""
    c = api(lambda: cli.comments.show(account_id=acc, comment_id=a.comentario)).data
    print(f"[quadro {c.timestamp}]\n{c.text}")
    if a.apagar:
        api(lambda: cli.comments.delete(account_id=acc, comment_id=a.comentario))
        print("    apagado")
        for p in VIDEOS.glob("*/*.json"):   # sai também do placar
            L = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(L, list) and (tira := [x for x in L if x.get("postado") == a.comentario]):
                for x in tira:
                    del x["postado"]; x["recusado"] = True
                gravar(p, L)
        placar()


p = argparse.ArgumentParser(); s = p.add_subparsers(dest="c", required=True)
x = s.add_parser("apagar"); x.add_argument("comentario"); x.add_argument("--apagar", action="store_true"); x.set_defaults(fn=apagar)
for nome, fn in (("listar", listar), ("comentarios", comentarios), ("baixar", baixar)):
    x = s.add_parser(nome); x.add_argument("alvo"); x.set_defaults(fn=fn)
    if nome == "baixar":
        x.add_argument("--saida", required=True); x.add_argument("--so"); x.add_argument("--com-4x5", action="store_true")
x = s.add_parser("postar"); x.add_argument("json"); x.add_argument("--so"); x.add_argument("--postar", action="store_true"); x.set_defaults(fn=postar)
a = p.parse_args()
try:
    a.fn(a)
except fio.TokenExpiredError:
    sys.exit("login do Frame.io expirou: rode fio.py login no terminal do app")
