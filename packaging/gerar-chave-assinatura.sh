#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# Cria o par de chaves Ed25519 que assina os pacotes do LEGIS. Rode UMA vez, no seu computador:
#   bash packaging/gerar-chave-assinatura.sh
# - a chave privada vai direto para o segredo LEGIS_CHAVE_ASSINATURA do repositório (gh secret set) e para um arquivo
#   que você guarda fora do Git (cofre de senhas); ela nunca aparece na tela;
# - a chave pública é gravada em packaging/chave-assinatura.pub, que os instaladores leem: faça o commit dela.
set -euo pipefail
cd "$(dirname "$0")/.."
[ ! -s packaging/chave-assinatura.pub ] || { echo "Já existe packaging/chave-assinatura.pub. Trocar a chave invalida as versões assinadas com a antiga; apague o arquivo se for mesmo isso."; exit 1; }
command -v gh >/dev/null || { echo "Precisa do gh (GitHub CLI) autenticado."; exit 1; }
SAIDA=${1:-$HOME/legis-chave-assinatura.pem}
[ ! -e "$SAIDA" ] || { echo "$SAIDA já existe."; exit 1; }
(umask 077; openssl genpkey -algorithm ed25519 -out "$SAIDA")
openssl pkey -in "$SAIDA" -pubout | sed '1d;$d' | tr -d '\n' > packaging/chave-assinatura.pub
echo >> packaging/chave-assinatura.pub
gh secret set LEGIS_CHAVE_ASSINATURA < "$SAIDA"
echo "Pronto."
echo "- Chave privada: $SAIDA (guarde num cofre de senhas e apague do disco; já está no segredo do GitHub)."
echo "- Chave pública: packaging/chave-assinatura.pub — faça o commit. A partir da próxima versão, os pacotes saem"
echo "  assinados e os instaladores recusam pacote sem assinatura válida."
