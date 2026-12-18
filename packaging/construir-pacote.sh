#!/bin/bash
# Gera o pacote completo de instalação para um Debian limpo:
#   dist/legis_<versão>_all.deb (+ .sha256)
#   dist/instalar-legis.sh
#   dist/legis-completo-<versão>.tar.gz  (instalador + .deb + LEIA-ME, para levar num pendrive)
#     bash packaging/construir-pacote.sh
set -euo pipefail
cd "$(dirname "$0")/.."
. packaging/assinatura.sh
rm -f dist/legis_*_all.deb dist/legis_*_all.deb.sha256 dist/legis_*_all.deb.sha256.sig dist/legis-completo-*.tar.gz dist/instalar-legis.sh
bash packaging/construir-deb.sh >/dev/null
DEB=$(ls dist/legis_*_all.deb)
NOME_DEB=$(basename "$DEB")
VERSAO=${NOME_DEB#legis_}; VERSAO=${VERSAO%_all.deb}
(cd dist && sha256sum "$NOME_DEB" > "$NOME_DEB.sha256")
rm -f "dist/$NOME_DEB.sha256.sig"; assinar "dist/$NOME_DEB.sha256"
instalador_com_chave dist/instalar-legis.sh

PASTA="legis-completo-$VERSAO"
OBRA=$(mktemp -d)
trap 'rm -rf "$OBRA"' EXIT
mkdir "$OBRA/$PASTA"
cp "$DEB" "dist/$NOME_DEB.sha256" "$OBRA/$PASTA/"
instalador_com_chave "$OBRA/$PASTA/instalar-legis.sh"
cp packaging/LEIA-ME.md "$OBRA/$PASTA/LEIA-ME.md"
tar -C "$OBRA" --owner=0 --group=0 -czf "dist/$PASTA.tar.gz" "$PASTA"
ls -la dist/
