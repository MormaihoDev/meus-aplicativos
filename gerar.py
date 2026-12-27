"""Gera o site na pasta _site a partir da pasta "aplicativos" e dos Releases do repositorio."""
import html, io, json, os, re, shutil, subprocess, sys, urllib.request, zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent
PASTA, SAIDA = RAIZ / "aplicativos", RAIZ / "_site"
FUSO = ZoneInfo("America/Sao_Paulo")
SISTEMAS = {**dict.fromkeys([".apk", ".apks", ".xapk", ".aab"], "Android"),
            **dict.fromkeys([".exe", ".msi", ".msix", ".appx", ".bat"], "Windows")}
EXTRAS = {".txt", ".png"}


def tamanho(b):
    for n, u in ((30, "GB"), (20, "MB")):
        if b >= 1 << n:
            return f"{b / (1 << n):.1f} {u}".replace(".", ",")
    return f"{max(1, b >> 10)} KB"


def data_git(arq):
    t = subprocess.run(["git", "log", "-1", "--format=%cI", "--", str(arq)], cwd=RAIZ,
                       capture_output=True, text=True).stdout.strip()
    return datetime.fromisoformat(t) if t else datetime.fromtimestamp(arq.stat().st_mtime, FUSO)


def icone_exe(arq):
    import pefile
    from PIL import Image
    pe = pefile.PE(str(arq), fast_load=True)
    pe.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
    if not hasattr(pe, "DIRECTORY_ENTRY_RESOURCE"):
        return None
    grupos, imagens = [], {}
    for tipo in pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if tipo.id in (3, 14):
            for e in tipo.directory.entries:
                d = e.directory.entries[0].data.struct
                b = pe.get_data(d.OffsetToData, d.Size)
                if tipo.id == 14:
                    grupos.append(b)
                else:
                    imagens[e.id] = b
    if not grupos:
        return None
    # Remonta um .ico: o cabecalho do grupo troca o id de cada imagem pela posicao dela.
    g, n = grupos[0], int.from_bytes(grupos[0][4:6], "little")
    cab, corpo = g[:6], b""
    for i in range(n):
        item = g[6 + 14 * i:20 + 14 * i]
        img = imagens[int.from_bytes(item[12:14], "little")]
        cab += item[:8] + len(img).to_bytes(4, "little") + (6 + 16 * n + len(corpo)).to_bytes(4, "little")
        corpo += img
    im = Image.open(io.BytesIO(cab + corpo)).convert("RGBA")
    im.thumbnail((128, 128))
    s = io.BytesIO()
    im.save(s, "PNG")
    return s.getvalue(), ".png"


def icone_apk(arq):
    with zipfile.ZipFile(arq) as z:
        c = [i for i in z.infolist() if i.file_size < 2_000_000
             and re.search(r"^res/.*(ic_launcher|app_icon)(_round)?\.(png|webp)$", i.filename)]
        if not c:
            return None
        m = max(c, key=lambda i: i.file_size)
        return z.read(m), Path(m.filename).suffix


def icone(arq):
    png = arq.with_suffix(".png")
    try:
        if png != arq and png.exists():
            return png.read_bytes(), ".png"
        if arq.suffix.lower() == ".exe":
            return icone_exe(arq)
        if arq.suffix.lower() == ".apk":
            return icone_apk(arq)
    except Exception as e:  # sem icone, a pagina mostra a letra
        print(f"Sem icone para {arq.name}: {e}", file=sys.stderr)
    return None


def da_pasta():
    todos = [f for f in PASTA.iterdir() if f.is_file() and not f.name.startswith(".")] if PASTA.exists() else []
    donos = {f.stem.lower() for f in todos if f.suffix.lower() not in EXTRAS}
    (SAIDA / "baixar").mkdir(parents=True)
    (SAIDA / "icone").mkdir()
    for n, f in enumerate(todos):
        extra = f.suffix.lower() in EXTRAS
        if extra and f.stem.lower() in donos:
            continue
        shutil.copy2(f, SAIDA / "baixar" / f.name)
        txt, ic = f.with_suffix(".txt"), icone(f)
        if ic:
            (SAIDA / "icone" / f"{n}{ic[1]}").write_bytes(ic[0])
        yield dict(nome=f.name, tam=f.stat().st_size, data=data_git(f), url="baixar/" + quote(f.name),
                   icone=f"icone/{n}{ic[1]}" if ic else None,
                   desc=txt.read_text("utf-8-sig", "replace").strip() if not extra and txt.exists() else "")


def dos_releases():
    """Arquivos com mais de 100 MB vao em Releases, que aceitam ate 2 GB por arquivo."""
    repo, chave = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GH_TOKEN")
    if not (repo and chave):
        return
    r = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases?per_page=100",
                               headers={"Authorization": f"Bearer {chave}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(r, timeout=30) as resp:
        for rel in json.load(resp):
            for a in [] if rel["draft"] else rel["assets"]:
                yield dict(nome=a["name"], tam=a["size"], data=datetime.fromisoformat(a["updated_at"].replace("Z", "+00:00")),
                           url=a["browser_download_url"], icone=None, desc="")


def main():
    shutil.rmtree(SAIDA, ignore_errors=True)
    apps = sorted([*da_pasta(), *dos_releases()], key=lambda a: a["data"], reverse=True)
    h, partes = html.escape, []
    for sistema in ("Android", "Windows", "Outros arquivos"):
        grupo = [a for a in apps if SISTEMAS.get(Path(a["nome"]).suffix.lower(), "Outros arquivos") == sistema]
        if not grupo:
            continue
        partes.append(f'<section data-sistema="{sistema}"><h2>{sistema}</h2><ul>')
        for a in grupo:
            p = Path(a["nome"])
            nome = h(p.stem.replace("_", " "))
            img = (f'<img class="icone" alt="" src="{a["icone"]}">' if a["icone"] else
                   f'<span class="icone letra" aria-hidden="true">{h((p.stem.strip("_ ") or "?")[0].upper())}</span>')
            desc = f'<p class="desc">{h(a["desc"])}</p>' if a["desc"] else ""
            partes.append(
                f'<li>{img}<div class="info"><div class="nome">{nome}</div><div class="meta">{h(p.suffix[1:].upper())} · '
                f'{tamanho(a["tam"])} · {a["data"].astimezone(FUSO):%d/%m/%Y %H:%M}</div>{desc}</div>'
                f'<a class="baixar" href="{h(a["url"])}" download aria-label="Baixar {nome}">Baixar</a></li>')
        partes.append("</ul></section>")
    if not apps:
        partes.append('<div class="vazio"><b>Nenhum aplicativo ainda.</b></div>')
    n = len(apps)
    sub = "Versões de teste" if not n else "1 versão de teste para baixar" if n == 1 else f"{n} versões de teste para baixar"
    pagina = (RAIZ / "pagina.html").read_text("utf-8")
    (SAIDA / "index.html").write_text(pagina.replace("{{SUB}}", sub).replace("{{LISTA}}", "".join(partes)), "utf-8")
    print(f"{n} aplicativo(s) no site.")


if __name__ == "__main__":
    main()
