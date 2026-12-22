"""Placar de ajustes por editor e gravidade. Conta só o que foi postado no Frame.io.

  placar.py          grava RELATORIOS/PLACAR_EDITORES.md e mostra a tabela
  placar.py mes 2026-12 [SELO]   grava os slides do mês em RELATORIOS/MENSAL/2026-12/project e a previa.html; SELO, ex.: Protótipo
  placar.py teste    autoteste

O editor vem do nome do relatório (<CODIGO>_<EDITOR>_V<n>.md); os ajustes, do campo "postado" que o
frameio_revisao.py grava em VIDEOS/<CODIGO>/*_V<n>.json. Comentário antigo sem gravidade fica fora dos percentuais.
"""
import base64, datetime, html, json, re, sys, tempfile
from collections import Counter
from pathlib import Path

RAIZ = Path.home() / "Desktop/Revisão"
NIVEIS = ("GRAVE", "MODERADA", "BAIXO")
MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
NOMES = {"Editor1": "Nome do Editor 1", "Editor2": "Nome do Editor 2"}
TIPOS = {   # campo "tipo" de cada ajuste: (nome, o que fazer para não repetir)
    "briefing": ("Item do briefing que faltou", "Marcar o briefing linha por linha com o vídeo pronto, antes de exportar."),
    "imagem_fala": ("Imagem não bate com a fala", "Ver cada take sem som e perguntar se ele mostra o que a fala diz: a ação, a parte do corpo e o objeto."),
    "legenda": ("Erro na legenda", "Ler a legenda inteira ao lado da copy, conferindo palavra, pontuação e o ponto de interrogação."),
    "texto_cobrindo": ("Texto cobrindo o cão ou o frasco", "Parar em cada take de frasco e de cão e mover a legenda ou o lettering para um espaço livre."),
    "lettering": ("Lettering rápido ou mal posicionado", "Fazer o lettering entrar com a palavra falada e ficar até o corte, dentro da zona segura."),
    "repetido": ("Take repetido", "Listar os takes do hook e do corpo. Na terceira vez que um aparecer, trocar por outro."),
    "continuidade": ("Cão ou cena fora de continuidade", "Conferir raça, pelo, cenário e horário do take com o cão e a cena da história."),
    "frasco": ("Problema no frasco", "Ampliar todo take de frasco: rótulo atual, integrado à cena e na tela quando o nome é falado."),
    "parasita": ("Parasita com cara fofa", "Usar parasita com aspecto de vilão, sem olhinhos nem sorriso."),
    "proibido": ("Conteúdo proibido na tela", "Procurar sangue, parte íntima e marca de terceiros em todo take real."),
    "corte": ("Corte, ritmo ou exportação", "Passar quadro a quadro nas emendas e conferir pausas, tela final e tamanho do arquivo."),
    "som": ("Problema no som", "Ouvir o vídeo inteiro com fone, acompanhando a copy."),
    "marca_dagua": ("Marca d'água ausente ou errada", "Aplicar o arquivo oficial na faixa de cima, de 0:00 ao fim, e conferir o export."),
    "reincidente": ("Correção pedida que não foi feita", "Abrir os comentários da versão anterior e marcar um por um antes de reenviar."),
}


def pendente(raiz, cod, v):
    """revisão com ajuste sugerido e nenhum postado: o Liwerton ainda não decidiu. Se recusou todos, cada um leva "recusado": true"""
    L = [c for p in (raiz / "VIDEOS" / cod).glob(f"*_V{v}.json") for c in json.loads(p.read_text(encoding="utf-8")) if isinstance(c, dict)]
    return any(not c.get("recusado") for c in L) and not any(c.get("postado") for c in L)


def contar(raiz):
    """{editor: {código: {gravidade: n}}}; vídeo revisado sem ajuste postado entra zerado"""
    ed, dono = {}, {}
    for p in sorted((raiz / "RELATORIOS").glob("*.md")):
        if m := re.fullmatch(r"(.+)_([^_]+)_V(\d+)", p.stem):
            cod, nome, v = m.groups()
            dono[cod, v] = nome.capitalize()
            if pendente(raiz, cod, v):
                continue
            ed.setdefault(nome.capitalize(), {}).setdefault(cod, dict.fromkeys((*NIVEIS, None), 0))
    vistos = set()
    for p in sorted((raiz / "VIDEOS").glob("*/*_V*.json")):
        L = json.loads(p.read_text(encoding="utf-8"))
        cod, v = p.parent.name, re.search(r"_V(\d+)$", p.stem)
        for c in L if isinstance(L, list) and v else []:
            if not c.get("postado") or c["postado"] in vistos:
                continue
            vistos.add(c["postado"])
            if (cod, v[1]) not in dono:
                sys.exit(f"{cod} V{v[1]} tem ajuste postado e não tem relatório <CODIGO>_<EDITOR>_V<n>.md")
            g = c.get("gravidade")
            ed[dono[cod, v[1]]][cod][g if g in NIVEIS else None] += 1
    return ed


def tabela(ed):
    o = ["# Placar de ajustes por editor", "", "Só ajustes aprovados pelo Liwerton e postados no Frame.io, somando todas as versões. Gerado por `placar.py`: não editar à mão.", "",
         "| Editor | Vídeos | Ajustes | Por vídeo | GRAVE | MODERADA | BAIXO | Sem gravidade |", "|---|---|---|---|---|---|---|---|"]
    det = ["", "## Por vídeo", "", "| Editor | Vídeo | GRAVE | MODERADA | BAIXO | Sem gravidade |", "|---|---|---|---|---|---|"]
    for nome, vs in sorted(ed.items()):
        s = {g: sum(v[g] for v in vs.values()) for g in (*NIVEIS, None)}
        t, base = sum(s.values()), sum(s[g] for g in NIVEIS)
        pc = " | ".join(f"{s[g]} ({s[g] / base:.0%})" if base else "0" for g in NIVEIS)
        o.append(f"| {nome} | {len(vs)} | {t} | {t / len(vs):.1f} | {pc} | {s[None]} |".replace(".", ","))
        det += [f"| {nome} | {c} | " + " | ".join(str(v[g]) for g in (*NIVEIS, None)) + " |" for c, v in sorted(vs.items())]
    return "\n".join(o + det) + "\n"


def do_mes(raiz, mes):
    """{editor: {"videos": {códigos}, "itens": [ajuste]}} do que foi postado em AAAA-MM"""
    ed, dono = {}, {}
    for p in sorted((raiz / "RELATORIOS").glob("*.md")):
        if m := re.fullmatch(r"(.+)_([^_]+)_V(\d+)", p.stem):
            cod, nome, v = m.groups(); dono[cod, v] = nome.capitalize()
            # shortcut: revisão sem ajuste postado usa a data do arquivo do relatório; guardar a data da revisão se relatórios antigos passarem a ser editados
            if datetime.date.fromtimestamp(p.stat().st_mtime).isoformat()[:7] == mes:
                sem = [c for q in (raiz / "VIDEOS" / cod).glob(f"*_V{v}.json") for c in json.loads(q.read_text(encoding="utf-8")) if c.get("postado")]
                if not sem and not pendente(raiz, cod, v):
                    ed.setdefault(nome.capitalize(), dict(videos=set(), itens=[]))["videos"].add(cod)
    vistos = set()
    for p in sorted((raiz / "VIDEOS").glob("*/*_V*.json")):
        v = re.search(r"_V(\d+)$", p.stem); L = json.loads(p.read_text(encoding="utf-8"))
        for c in L if v and isinstance(L, list) else []:
            if c.get("postado") and c["postado"] not in vistos and c.get("postado_em", "")[:7] == mes:
                vistos.add(c["postado"])
                e = ed.setdefault(dono[p.parent.name, v[1]], dict(videos=set(), itens=[]))
                e["videos"].add(p.parent.name); e["itens"].append(dict(c, video=p.parent.name))
    return ed


def n1(x):
    return f"{x:.1f}".replace(".", ",")


def pl(n, um, varios):
    return f"{n} {um if n == 1 else varios}"


LOGO = ('<svg class="{c}" width="{w}" height="{h}" viewBox="0 0 46 42" aria-label="Logo da agência">'
        '<rect width="46" height="42" rx="8" fill="#fff"/></svg>')


def logo(classe, w):
    return LOGO.format(c=classe, w=w, h=round(w * 42 / 46))


def T(s):
    """texto seguro para o slide, com aspas curvas"""
    return html.escape(re.sub(r'"([^"]*)"', "“\\1”", s), quote=False)


def img(fotos, nome, classe, rosto=False):
    u = fotos.get(nome.lower() + ("_rosto" if rosto else ""))
    if u:
        return f'<img class="{classe}" src="{html.escape(u)}" alt="Foto de {T(NOMES.get(nome, nome))}">'
    return f'<div class="{classe} semfoto"><p>{"".join(x[0] for x in NOMES.get(nome, nome).split()[:2])}</p></div>'


def niveis(itens):
    """barra e legenda de gravidade"""
    g = Counter(c.get("gravidade") if c.get("gravidade") in NIVEIS else None for c in itens)
    base = sum(g[x] for x in NIVEIS)
    ordem = [(x, x.capitalize(), x[0]) for x in NIVEIS] + [(None, "Sem gravidade", "S")]
    barra = "".join(f'<div class="{k}" style="flex:{g[x]}"></div>' for x, _, k in ordem if g[x])
    leg = "".join(f'<div class="it"><div class="q {k}"></div><p>{n} {g[x]}{f" ({g[x] / base:.0%})" if x else ""}</p></div>' for x, n, k in ordem if g[x])
    return f'<div class="barra">{barra}</div>', f'<div class="leg">{leg}</div>'


def slides(raiz, mes, fotos, selo=""):
    """{id: html} na ordem do deck, e o título"""
    a, m = map(int, mes.split("-"))
    ant = do_mes(raiz, f"{a - (m == 1)}-{(m - 2) % 12 + 1:02d}")
    ed = dict(sorted(do_mes(raiz, mes).items()))
    if not ed:
        sys.exit(f"nenhuma revisão em {mes}")
    todos = [dict(c, editor=n) for n, e in ed.items() for c in e["itens"]]
    videos = sum(len(e["videos"]) for e in ed.values())
    fim = min(datetime.date.today(), datetime.date(a + m // 12, m % 12 + 1, 1) - datetime.timedelta(1)).strftime("%d/%m/%Y")
    selo = f"{selo}. " if selo else ""
    pe = f'<div class="pe">{logo("mini", 34)}<p>Revisões de {MESES[m - 1]} de {a}. {selo}Dados até {fim}.</p></div>'
    S = {}

    def sl(i, classe, corpo, notas=""):
        S[i] = f'<section id="{i}" class="{classe}" lang="pt-BR" data-transition="fade">\n{corpo}\n' + (f"<aside>{T(notas)}</aside>\n" if notas else "") + "</section>\n"

    # shortcut: capa e slide do time cabem até 5 editores; refazer a grade se entrar mais gente
    grade = "".join(img(fotos, n, "tile", True) for n in list(ed)[:5])
    sl("capa", "capa", f'<div class="grade">{grade}<div class="tile marca">{logo("grande", 210)}</div></div>'
       f'<div class="lado"><p class="sobre">Agência e marca</p><h1>Revisões de {MESES[m - 1]}</h1><p class="sub">O que mais se repetiu nos ajustes e o que cada editor pode melhorar.</p></div>'
       f'<p class="data">{selo}Dados até {fim}.</p>')

    graves = sum(c.get("gravidade") == "GRAVE" for c in todos)
    sem = sum(c.get("gravidade") not in NIVEIS for c in todos)
    nota = "Conta só ajuste aprovado na revisão e postado no Frame.io."
    if sem:
        nota += f" {pl(sem, 'ajuste foi postado', 'ajustes foram postados')} antes de existir a gravidade e {'fica' if sem == 1 else 'ficam'} fora das porcentagens."
    sl("numeros", "numeros", f'<h2>O mês em números</h2><div class="trio"><div class="n principal"><p class="gig">{len(todos)}</p><p class="rot">ajustes postados</p></div>'
       f'<div class="n"><p class="gig">{videos}</p><p class="rot">{"vídeo revisado" if videos == 1 else "vídeos revisados"}</p></div><div class="n"><p class="gig">{n1(len(todos) / videos)}</p><p class="rot">ajustes por vídeo</p></div>'
       f'<div class="n"><p class="gig">{graves}</p><p class="rot">{"grave" if graves == 1 else "graves"}</p></div></div><p class="nota">{nota}</p>{pe}')

    rank = Counter(c["tipo"] for c in todos).most_common()
    if rank:
        vis = rank[:8]; resto = sum(n for _, n in rank[8:])
        lin = "".join(f'<div class="lin{" top" if k == 0 else ""}"><p class="nome">{T(TIPOS[t][0])}</p><div class="trilho"><div class="fio" style="width:{round(880 * n / vis[0][1])}px"></div><p class="val">{n}</p></div></div>' for k, (t, n) in enumerate(vis))
        fora = f'<p class="nota">Outros tipos somam {pl(resto, "ajuste", "ajustes")}.</p>' if resto else ""
        quem = "\n".join(f"{TIPOS[t][0]} ({n}): " + ", ".join(f"{k} {q}" for k, q in Counter(c["editor"] for c in todos if c["tipo"] == t).most_common()) for t, n in rank)
        sl("ranking", "ranking", f'<h2>Os ajustes que mais se repetiram</h2><div class="graf">{lin}</div>{fora}{pe}', quem)

    cart = ""
    for n, e in ed.items():
        b, _ = niveis(e["itens"])
        cart += f'<div class="cart">{img(fotos, n, "rosto", True)}<h3>{T(n)}</h3><p class="med">{n1(len(e["itens"]) / len(e["videos"]))}</p><p class="cap">{pl(len(e["itens"]), "ajuste", "ajustes")} em {pl(len(e["videos"]), "vídeo", "vídeos")}</p>{b}</div>'
    leg = "".join(f'<div class="it"><div class="q {k}"></div><p>{t}</p></div>' for k, t in (("G", "Grave"), ("M", "Moderada"), ("B", "Baixo"), ("S", "Sem gravidade")) if k != "S" or sem)
    sl("time", "time", f'<h2>Ajustes por vídeo de cada editor</h2><div class="cartoes">{cart}</div><div class="leg">{leg}</div>{pe}',
       "Com poucos vídeos por pessoa, um vídeo só muda muito a média. Olhar a tendência dos próximos meses antes de comparar pessoas.")

    for n, e in ed.items():
        it, nv = e["itens"], len(e["videos"])
        peso = lambda c: {"GRAVE": 3, "MODERADA": 2, "BAIXO": 1}.get(c.get("gravidade"), 0)
        foco = sorted(Counter(c["tipo"] for c in it).items(), key=lambda x: (-x[1], -max(peso(c) for c in it if c["tipo"] == x[0])))[:3]   # empate: o mais grave primeiro
        pts = ""
        for t, q in foco:
            ex = max((c for c in it if c["tipo"] == t), key=lambda c: (peso(c), len(c["titulo"])))
            pts += f'<div class="ponto"><p class="qtd">{q}</p><div class="txt"><h3>{T(TIPOS[t][0])}</h3><p class="ex">Exemplo na {T(ex["video"])}: {T(ex["titulo"])}</p><p class="dica">{T(TIPOS[t][1])}</p></div></div>'
        b, l = niveis(it)
        antes = ant.get(n)
        comp = f' Mês anterior: {n1(len(antes["itens"]) / len(antes["videos"]))}.' if antes else ""
        sl(n.lower(), "pessoa", f'{img(fotos, n, "retrato")}<div class="ficha"><h2>{T(NOMES.get(n, n))}</h2><p class="res">{n1(len(it) / nv)} por vídeo: {pl(len(it), "ajuste", "ajustes")} em {pl(nv, "vídeo", "vídeos")}.{comp}</p>'
           + (f'{b}{l}<div class="pontos">{pts}</div>' if it else '<p class="res">Nenhum ajuste postado neste mês.</p>') + "</div>",
           f"Todos os ajustes do mês ({', '.join(sorted(e['videos']))}):\n" + "\n".join(f"- {c['video']}, {TIPOS[c['tipo']][0].lower()}: {c['titulo']}" for c in it))

    if rank:
        tres = rank[:3]
        col = "".join(f'<div class="hab"><p class="hq">{n}</p><h3>{T(TIPOS[t][0])}</h3><p>{T(TIPOS[t][1])}</p></div>' for t, n in tres)
        sl("foco", "foco", f'<h2>O foco do próximo mês: {sum(n for _, n in tres)} dos {len(todos)} ajustes vieram daqui</h2><div class="habs">{col}</div>')
    return S, f"Revisões de {MESES[m - 1]} de {a}"


CSS = """:root{--bg:#0b080a;--painel:#1b1418;--ink:#fbf3f8;--mut:#c9b6c1;--rosa:#ff86db}
body{font-family:Inter,Arial,sans-serif;color:#fbf3f8}
section{background:#0b080a;color:#fbf3f8;padding:112px 128px 160px;display:flex;flex-direction:column}
h1,h2,h3{font-family:Sora,Arial,sans-serif;margin:0;font-weight:700;line-height:1.1;letter-spacing:-1px}
h2{font-size:64px}h3{font-size:32px;letter-spacing:0}p{margin:0;font-size:28px;line-height:1.4}
.pe{position:absolute;left:128px;bottom:56px;width:1664px;display:flex;align-items:center;gap:18px}.pe p{font-size:24px;color:#c9b6c1}
.nota{font-size:24px;color:#c9b6c1;width:1300px}
.G{background:#ff3fc0}.M{background:#ff9fe0}.B{background:#ffe3f4}.S{background:#6b5a64}
.barra{display:flex;gap:4px;height:20px;width:100%;flex-shrink:0}.leg{display:flex;gap:36px}.it{display:flex;align-items:center;gap:12px}.q{width:20px;height:20px;border-radius:4px}.it p{font-size:24px;color:#fbf3f8;white-space:nowrap}
.semfoto{background:linear-gradient(90deg,#fff1f7,#fe7fdc);display:flex;align-items:center;justify-content:center}.semfoto p{font-family:Sora,Arial,sans-serif;font-weight:700;font-size:64px;color:#0b080a}
.capa{padding:0}.grade{position:absolute;left:1200px;top:0;width:720px;height:1080px;display:grid;grid-template-columns:360px 360px;grid-template-rows:360px 360px 360px}
.tile{width:360px;height:360px;object-fit:cover}.marca{background:#1b1418;display:flex;align-items:center;justify-content:center}
.lado{position:absolute;left:128px;top:260px;width:1000px;display:flex;flex-direction:column;gap:36px}
.sobre{font-size:28px;color:#ff86db;font-weight:600}h1{font-size:120px;letter-spacing:-3px;line-height:1.02}.sub{font-size:36px;color:#c9b6c1;width:860px}
.data{position:absolute;left:128px;bottom:80px;width:900px;font-size:24px;color:#c9b6c1}
.numeros{justify-content:space-between}.trio{display:grid;grid-template-columns:1.5fr 1fr 1fr 1fr;gap:24px}
.n{background:#1b1418;border-radius:20px;padding:48px 40px;display:flex;flex-direction:column;justify-content:space-between;gap:120px}.gig{font-family:Sora,Arial,sans-serif;font-weight:700;font-size:120px;line-height:1;letter-spacing:-4px}
.principal{background:linear-gradient(90deg,#fff1f7,#fe7fdc)}.principal .gig,.principal .rot{color:#0b080a}
.graf{display:flex;flex-direction:column;gap:22px;margin-top:64px;margin-bottom:36px}.lin{display:flex;align-items:center;gap:40px}.nome{width:620px;font-size:32px}.trilho{display:flex;align-items:center;gap:20px}
.fio{height:44px;background:#6b5a64;border-radius:0 6px 6px 0}.top .fio{background:linear-gradient(90deg,#fff1f7,#fe7fdc)}.top .nome{font-weight:600}.val{font-family:Sora,Arial,sans-serif;font-weight:700;font-size:32px}
.time{justify-content:space-between}.cartoes{display:flex;gap:24px}.cart{flex:1;background:#1b1418;border-radius:20px;padding:24px 24px 32px;display:flex;flex-direction:column;gap:14px}
.rosto{width:264px;height:264px;object-fit:cover;border-radius:12px}.med{font-family:Sora,Arial,sans-serif;font-weight:700;font-size:64px;line-height:1.1}.cap{font-size:24px;color:#c9b6c1;white-space:nowrap}
.pessoa{padding:0}.retrato{position:absolute;left:0;top:0;width:720px;height:1080px;object-fit:cover}
.ficha{position:absolute;left:800px;top:72px;width:1020px;height:936px;display:flex;flex-direction:column;gap:20px}.res{font-size:28px;color:#c9b6c1}
.pontos{display:flex;flex-direction:column;gap:26px;margin-top:16px}.ponto{display:flex;gap:32px;border-top:2px solid #3a2c34;padding-top:24px}
.qtd{font-family:Sora,Arial,sans-serif;font-weight:700;font-size:64px;line-height:1;color:#ff86db;width:64px}.txt{flex:1;display:flex;flex-direction:column;gap:10px}.ex{font-size:24px;color:#c9b6c1}.dica{font-size:28px}
.foco{background:linear-gradient(90deg,#fff1f7,#fe7fdc);color:#0b080a;padding:112px 128px 128px;justify-content:space-between}.foco h2,.foco h3,.foco p{color:#0b080a}.foco h2{width:1400px}
.habs{display:flex;gap:24px}.hab{flex:1;background:#0b080a;border-radius:20px;padding:44px 40px 52px;display:flex;flex-direction:column;gap:20px}.hab h3,.hab p{color:#fbf3f8}.hab .hq{font-family:Sora,Arial,sans-serif;font-weight:700;font-size:120px;line-height:1;color:#ff86db}
@keyframes sobe{from{opacity:0;transform:translateY(24px)}to{opacity:1;transform:none}}
.lin,.cart,.ponto,.n,.hab{animation:sobe .45s ease-out both}
"""


def deck(raiz, mes, selo=""):
    """grava RELATORIOS/MENSAL/<mes>/project, pronto para o artefato do tipo Slides, e uma prévia local"""
    o = raiz / "RELATORIOS/MENSAL" / mes
    f = o / "fotos.json"
    fotos = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    S, titulo = slides(raiz, mes, fotos, selo)
    (o / "project/slides").mkdir(parents=True, exist_ok=True)
    for p in (o / "project/slides").glob("*.html"):
        p.unlink()
    for i, h in S.items():
        (o / f"project/slides/{i}.html").write_text(h, encoding="utf-8")
    pessoas = next(i for i, h in S.items() if 'class="pessoa"' in h)
    href = "https://fonts.googleapis.com/css2?family=Sora:wght@400..800&family=Inter:wght@400;600&display=swap"
    idx = {"v": 5, "createdOnFiles": {"v": 1, "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, "lists": "css",
           "format": {"v": 1, "shared": ["project/deck.css"]}, "title": titulo + (f" ({selo.lower()})" if selo else ""), "order": list(S), "cover": "capa",
           "sections": {"mes": {"description": "O mês em números e os ajustes que mais se repetiram", "start": "capa"}, "editores": {"description": "Cada editor: o que mais errou e o que melhorar", "start": pessoas}},
           "faces": {"sora": {"family": "Sora", "href": href}, "inter": {"family": "Inter", "href": href}}, "designSystems": []}
    if "foco" in S:
        idx["sections"]["foco"] = {"description": "O foco do próximo mês", "start": "foco"}
    (o / "project/deck.json").write_text(json.dumps(idx, indent=1, ensure_ascii=False), encoding="utf-8")
    (o / "project/deck.css").write_text(CSS, encoding="utf-8")
    corpo = "".join(S.values())
    for k, u in fotos.items():
        p = raiz / "RELATORIOS/EDITORES" / f"{k}.jpg"
        if p.exists():
            corpo = corpo.replace(u, "data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode())
    (o / "previa.html").write_text(f'<!DOCTYPE html><meta charset="utf-8"><title>{titulo}</title><link rel="stylesheet" href="{href}"><style>{CSS}body{{margin:0}}section{{position:relative;width:1920px;height:1080px;box-sizing:border-box;overflow:hidden}}aside{{display:none}}*{{animation:none!important}}</style>{corpo}', encoding="utf-8")
    return o


def atualizar(raiz=RAIZ):
    """placar e slides do mês corrente; o frameio_revisao.py chama depois de postar ou apagar"""
    t = tabela(contar(raiz))
    (raiz / "RELATORIOS/PLACAR_EDITORES.md").write_text(t, encoding="utf-8")
    hoje = datetime.date.today()
    mes = f"{hoje:%Y-%m}"
    fim = (hoje + datetime.timedelta(1)).month != hoje.month
    return t, deck(raiz, mes, "" if fim else "Parcial") if do_mes(raiz, mes) else None


def teste():
    with tempfile.TemporaryDirectory() as d:
        r = Path(d); (r / "RELATORIOS").mkdir(); (r / "VIDEOS/X1").mkdir(parents=True)
        for n in ("X1_ANA_V1", "X1_ANA_V2", "X2_ANA_V1"):
            (r / f"RELATORIOS/{n}.md").write_text("x")
        c = lambda g, i: dict(gravidade=g, **({"postado": i} if i else {}))
        (r / "VIDEOS/X1/AJUSTES_V1.json").write_text(json.dumps([c("GRAVE", "a"), c("BAIXO", None), c(None, "b")]))
        (r / "VIDEOS/X1/AJUSTES_V2.json").write_text(json.dumps([c("BAIXO", "c"), c("GRAVE", "a")]))
        t = tabela(contar(r))
        assert "| Ana | 2 | 3 | 1,5 | 1 (50%) | 0 (0%) | 1 (50%) | 1 |" in t and "| Ana | X2 | 0 | 0 | 0 | 0 |" in t, t
        (r / "VIDEOS/X1/AJUSTES_V1.json").write_text(json.dumps([dict(c("GRAVE", "a"), tipo="legenda", titulo="<x>", postado_em="2030-01-31"), dict(c("BAIXO", "z"), tipo="som", titulo="y", postado_em="2030-02-01")]))
        (r / "RELATORIOS/X3_ANA_V1.md").write_text("x"); (r / "VIDEOS/X3").mkdir()
        x3 = lambda **k: (r / "VIDEOS/X3/AJUSTES_V1.json").write_text(json.dumps([dict(c("GRAVE", None), **k)]))
        x3(); assert "X3" not in contar(r)["Ana"], "sem decisão não conta"
        x3(recusado=True); assert sum(contar(r)["Ana"]["X3"].values()) == 0, "tudo recusado conta zerado"
        x3()
        t, o = atualizar(r)
        assert (r / "RELATORIOS/PLACAR_EDITORES.md").read_text(encoding="utf-8") == t and (o / "project/deck.json").exists()
        s1, s2 = ("".join(slides(r, x, {})[0].values()) for x in ("2030-01", "2030-02"))
        assert "&lt;x&gt;" in s1 and "Problema no som" not in s1 and "Mês anterior: 1,0" in s2
    print("autoteste ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["teste"]:
        teste()
    elif len(sys.argv) in (3, 4) and sys.argv[1] == "mes" and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", sys.argv[2]):
        print(deck(RAIZ, *sys.argv[2:]))
    elif len(sys.argv) > 1:
        sys.exit(__doc__)
    else:
        t = tabela(contar(RAIZ))
        (RAIZ / "RELATORIOS/PLACAR_EDITORES.md").write_text(t, encoding="utf-8")
        print(t)
