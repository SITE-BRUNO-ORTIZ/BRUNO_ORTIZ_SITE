"""Vigia do site: confere se o site está no ar, indexável, protegido e sem código estranho.

Roda pelo GitHub Actions (.github/workflows/vigia.yml) a cada hora e depois de cada mudança na main.
Se algo der errado, abre um aviso (issue) no repositório marcando o dono; quando tudo volta ao normal,
fecha o aviso sozinho. Não mexe no site.
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

SITE = "https://brunoaprovaconcurso.com.br"
UA = "Mozilla/5.0 (compatible; VigiaSiteBruno/1.0; +https://github.com/SITE-BRUNO-ORTIZ/BRUNO_ORTIZ_SITE)"
DONO = "SITE-BRUNO-ORTIZ"
ROTULO = "vigia"

# Únicos domínios externos que o código do site pode chamar. Um domínio novo aqui fora = alerta
# (pode ser código injetado). Se a agência adicionar um serviço de verdade, inclua o domínio nesta lista.
DOMINIOS_PERMITIDOS = {
    "brunoaprovaconcurso.com.br", "wa.me", "api.whatsapp.com", "fonts.googleapis.com", "fonts.gstatic.com",
    "schema.org", "www.youtube.com", "www.youtube-nocookie.com", "i.ytimg.com", "www.facebook.com", "connect.facebook.net",
    "www.google.com", "www.googletagmanager.com", "static.metricool.com",
}
PALAVRAS_PROIBIDAS = re.compile(r"tutoria|\btutor\b|gr[aá]tis|gratuit[oa]", re.I)

problemas, avisos = [], []


def pegar(url, seguir=True, tentativas=2):
    """Devolve (status, headers, corpo, url_final). Status 0 = não conectou."""
    ultimo = (0, {}, b"", url)
    for i in range(tentativas):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache"})
        try:
            if seguir:
                with urllib.request.urlopen(req, timeout=25) as r:
                    return r.status, dict(r.headers), r.read(), r.geturl()
            opener = urllib.request.build_opener(SemRedirecionar)
            with opener.open(req, timeout=25) as r:
                return r.status, dict(r.headers), r.read(), r.geturl()
        except urllib.error.HTTPError as e:
            ultimo = (e.code, dict(e.headers or {}), e.read() if hasattr(e, "read") else b"", url)
            if e.code < 500 and e.code != 429:
                return ultimo
        except Exception as e:  # noqa: BLE001
            ultimo = (0, {}, str(e).encode(), url)
        time.sleep(20 * (i + 1))
    return ultimo


class SemRedirecionar(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def desafio_cloudflare(headers):
    h = {k.lower(): v for k, v in headers.items()}
    return h.get("cf-mitigated") == "challenge"


def h(headers, nome):
    return {k.lower(): v for k, v in headers.items()}.get(nome.lower(), "")


# 1) Página inicial no ar, indexável e com a proteção ligada
st, hd, corpo, _ = pegar(SITE + "/")
html = corpo.decode("utf-8", "ignore")
if st == 403 and desafio_cloudflare(hd):
    avisos.append("O Cloudflare pediu verificação ao robô (normal de vez em quando); pulei os testes da página inicial.")
elif st != 200:
    problemas.append(f"A página inicial respondeu {st} (o certo é 200). O site pode estar fora do ar.")
else:
    if f'<link rel="canonical" href="{SITE}/">' not in html:
        problemas.append("A página inicial perdeu a tag canonical.")
    if re.search(r'<meta[^>]+name="robots"[^>]+noindex', html, re.I) or "noindex" in h(hd, "x-robots-tag").lower():
        problemas.append("A página inicial está com NOINDEX: o Google pode tirar o site da busca.")
    if "Bruno Ortiz" not in html:
        problemas.append("A página inicial não mostra mais o nome Bruno Ortiz (conteúdo trocado?).")
    if PALAVRAS_PROIBIDAS.search(re.sub(r"<script.*?</script>", "", html, flags=re.S)):
        problemas.append("Apareceu no site uma palavra proibida (tutoria/tutor/grátis/gratuito).")
    for nome in ("strict-transport-security", "x-content-type-options", "content-security-policy", "x-frame-options"):
        if not h(hd, nome):
            problemas.append(f"O cabeçalho de segurança {nome} sumiu (conferir Headers no Render).")
    # O app.js no ar tem de ser igual ao do repositório
    m = re.search(r'src="(assets/app\.js[^"]*)"', html)
    if m:
        st_js, hd_js, js, _ = pegar(f"{SITE}/{m.group(1)}")
        local = open("assets/app.js", "rb").read()
        if st_js == 200 and hashlib.sha256(js).hexdigest() != hashlib.sha256(local).hexdigest():
            time.sleep(120)
            st_js, hd_js, js, _ = pegar(f"{SITE}/{m.group(1)}&vigia={int(time.time())}" if "?" in m.group(1) else f"{SITE}/{m.group(1)}?vigia={int(time.time())}")
            if st_js == 200 and hashlib.sha256(js).hexdigest() != hashlib.sha256(local).hexdigest():
                problemas.append("O arquivo assets/app.js no ar está DIFERENTE do repositório (possível alteração fora do GitHub).")

# 2) www e http levam para o endereço oficial
for origem in ("https://www.brunoaprovaconcurso.com.br/", "http://brunoaprovaconcurso.com.br/"):
    st, hd, _, final = pegar(origem)
    if st == 403 and desafio_cloudflare(hd):
        continue
    if st != 200 or not final.startswith(SITE + "/"):
        problemas.append(f"{origem} não leva para {SITE}/ (status {st}, foi para {final}).")

# 3) robots.txt e sitemap.xml
st, _, corpo, _ = pegar(SITE + "/robots.txt")
robots = corpo.decode("utf-8", "ignore")
if st != 200:
    problemas.append(f"robots.txt respondeu {st}.")
elif re.search(r"^\s*Disallow:\s*/\s*$", robots, re.M):
    problemas.append("O robots.txt está bloqueando o site inteiro para o Google (Disallow: /).")
st, _, corpo, _ = pegar(SITE + "/sitemap.xml")
sitemap = corpo.decode("utf-8", "ignore")
if st != 200 or "<urlset" not in sitemap:
    problemas.append(f"sitemap.xml com problema (status {st}).")
else:
    for url in re.findall(r"<loc>([^<]+)</loc>", sitemap):
        s, hdp, _, _ = pegar(url)
        if s == 403 and desafio_cloudflare(hdp):
            continue
        if s != 200:
            problemas.append(f"Página do sitemap fora do ar: {url} (status {s}).")

# 4) Pastas internas bloqueadas pelo Cloudflare
st, hd, _, _ = pegar(SITE + "/.github/workflows/vigia.yml", tentativas=1)
if st == 200:
    problemas.append("A pasta /.github/ voltou a abrir no site (regra 'Bloquear caminhos sensíveis' do Cloudflare desligada?).")

# 5) Código do repositório: só domínios conhecidos e nada de script externo novo no HTML
arquivos = [f for f in os.listdir(".") if f.endswith(".html")] + [os.path.join("assets", f) for f in os.listdir("assets") if f.endswith(".js")]
for arq in sorted(arquivos):
    txt = open(arq, encoding="utf-8", errors="ignore").read()
    for dom in set(re.findall(r"https?://([A-Za-z0-9.-]+)", txt)):
        if dom.lower() not in DOMINIOS_PERMITIDOS:
            problemas.append(f"Domínio desconhecido no código: {dom} (arquivo {arq}). Pode ser código injetado.")
    if arq.endswith(".html"):
        for src in re.findall(r'<script[^>]+src="([^"]+)"', txt):
            if src.startswith(("http://", "https://", "//")):
                problemas.append(f"Script externo no HTML: {src} (arquivo {arq}).")
        if re.search(r"<iframe[^>]+src=\"(?!https://www\.youtube-nocookie\.com/)", txt):
            problemas.append(f"iframe desconhecido em {arq}.")

# Resultado
print("PROBLEMAS:", json.dumps(problemas, ensure_ascii=False, indent=1))
print("AVISOS:", json.dumps(avisos, ensure_ascii=False, indent=1))

token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
if not token or not repo:
    sys.exit(1 if problemas else 0)


def api(metodo, caminho, dados=None):
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}{caminho}", method=metodo,
                                 data=json.dumps(dados).encode() if dados is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "User-Agent": UA, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read() or b"null")


try:
    api("POST", "/labels", {"name": ROTULO, "color": "d73a4a", "description": "Avisos automáticos do vigia do site"})
except urllib.error.HTTPError:
    pass  # já existe
abertos = api("GET", f"/issues?state=open&labels={ROTULO}&per_page=5")
if problemas and not abertos:
    corpo = (f"@{DONO} o vigia do site encontrou problema(s) agora:\n\n" + "\n".join(f"- {p}" for p in problemas)
             + "\n\nNada foi alterado no site. Peça para a agência (Claude) conferir. Este aviso fecha sozinho quando tudo voltar ao normal.")
    api("POST", "/issues", {"title": "ALERTA do vigia: algo saiu do normal no site", "body": corpo, "labels": [ROTULO]})
elif not problemas and abertos:
    for iss in abertos:
        api("POST", f"/issues/{iss['number']}/comments", {"body": "Tudo voltou ao normal. Fechando o aviso."})
        api("PATCH", f"/issues/{iss['number']}", {"state": "closed"})
sys.exit(1 if problemas else 0)
