#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# Assinatura Ed25519 dos pacotes publicados (só openssl, que já vem no Debian/Ubuntu).
#
# O .sha256 de cada pacote é assinado; o instalador confere a assinatura com a chave pública embutida nele antes de
# conferir o SHA-256. Assim, trocar o pacote E o .sha256 na release não basta: falta a chave privada, que fica só no
# segredo LEGIS_CHAVE_ASSINATURA do GitHub (PEM). Para criar o par: bash packaging/gerar-chave-assinatura.sh
#
#   . packaging/assinatura.sh
#   assinar ARQUIVO          # cria ARQUIVO.sig (base64); sem LEGIS_CHAVE_ASSINATURA não faz nada
#   conferir ARQUIVO CHAVE   # CHAVE = chave pública em base64 (uma linha); sai 1 se não confere

assinar() {
  local arq=$1
  if [ -z "${LEGIS_CHAVE_ASSINATURA:-}" ]; then
    echo "  (sem LEGIS_CHAVE_ASSINATURA: $(basename "$arq") publicado sem assinatura)"
    return 0
  fi
  local d; d=$(mktemp -d)
  (umask 077; printf '%s\n' "$LEGIS_CHAVE_ASSINATURA" > "$d/chave.pem")
  openssl pkeyutl -sign -rawin -inkey "$d/chave.pem" -in "$arq" | base64 -w0 > "$arq.sig"
  rm -rf "$d"
  echo "  $(basename "$arq") assinado"
}

conferir() {
  local arq=$1 chave=$2 sig=${3:-$1.sig} d ok=0
  d=$(mktemp -d)
  { echo "-----BEGIN PUBLIC KEY-----"; echo "$chave"; echo "-----END PUBLIC KEY-----"; } > "$d/pub.pem"
  base64 -d "$sig" > "$d/sig" 2>/dev/null || ok=1
  [ "$ok" = 0 ] && openssl pkeyutl -verify -rawin -pubin -inkey "$d/pub.pem" -in "$arq" -sigfile "$d/sig" >/dev/null 2>&1 || ok=1
  rm -rf "$d"
  return $ok
}

# instalar-legis.sh com a chave pública embutida (ele roda sozinho, baixado da release)
instalador_com_chave() {
  local destino=$1 raiz chave=""
  raiz=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
  [ -s "$raiz/chave-assinatura.pub" ] && chave=$(tr -d ' \n' < "$raiz/chave-assinatura.pub")
  [[ "$chave" =~ ^[A-Za-z0-9+/=]*$ ]] || { echo "packaging/chave-assinatura.pub inválida"; return 1; }
  sed "s|^CHAVE_ASSINATURA=\"\"  # preenchida na publicação$|CHAVE_ASSINATURA=\"$chave\"  # preenchida na publicação|" \
    "$raiz/instalar-legis.sh" > "$destino"
  chmod 0755 "$destino"
}
