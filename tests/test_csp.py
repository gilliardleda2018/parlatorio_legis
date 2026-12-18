"""CSP sem 'unsafe-inline': nenhum onclick="…" nas telas e todo <script> da página com o nonce da resposta."""
import re
import unittest
import urllib.request

from apoio import RAIZ, TesteComServidor

PAGINAS = ["/", "/presidente", "/parlamentar", "/participe", "/sessao/x", "/transparencia", "/verificar", "/telao"]


class SemJavascriptInline(unittest.TestCase):
    def test_nenhum_handler_inline_nos_arquivos(self):
        for f in sorted((RAIZ / "public").glob("*.*")):
            if f.suffix not in (".html", ".js") or f.name == "eventos.js":
                continue
            achados = re.findall(r"\son(?:click|input|change|submit|keydown|keyup|load|error|blur|focus)=[\"']", f.read_text())
            self.assertEqual(achados, [], f.name)

    def test_paginas_carregam_eventos_js_primeiro(self):
        for f in sorted((RAIZ / "public").glob("*.html")):
            t = f.read_text()
            scripts = re.findall(r"<script\b[^>]*>", t)
            if scripts:
                self.assertIn('src="/eventos.js"', scripts[0], f.name)


class CspNoServidor(TesteComServidor):
    def test_nonce_por_resposta(self):
        nonces = set()
        for caminho in PAGINAS:
            with urllib.request.urlopen(self.s.base + caminho, timeout=10) as r:
                csp = r.headers["Content-Security-Policy"]
                corpo = r.read().decode()
            self.assertNotIn("unsafe-inline", csp, caminho)
            # VLibras: vlibras.gov.br/app redireciona para o jsDelivr; só o repositório oficial, nunca o CDN inteiro
            self.assertIn("https://cdn.jsdelivr.net/gh/spbgovbr-vlibras/", csp)
            self.assertNotRegex(csp, r"https://cdn\.jsdelivr\.net(?:\s|$|/\s)")
            nonce = re.search(r"'nonce-([A-Za-z0-9_-]+)'", csp).group(1)
            nonces.add(nonce)
            for tag in re.findall(r"<script\b[^>]*>", corpo):
                self.assertIn(f'nonce="{nonce}"', tag, (caminho, tag))
        self.assertEqual(len(nonces), len(PAGINAS))   # um nonce novo a cada resposta


if __name__ == "__main__":
    unittest.main()
