#!/bin/bash
# LEGIS — instalação completa num servidor Debian 12/13 (ou Ubuntu 24.04) limpo.
#
#   curl -fsSLO https://github.com/gilliardleda2018/parlatorio_legis/releases/latest/download/instalar-legis.sh
#   sudo bash instalar-legis.sh
#
# Ou, do pacote completo (pendrive, sem baixar o .deb de novo):
#   tar xzf legis-completo-<versão>.tar.gz && cd legis-completo-<versão> && sudo bash instalar-legis.sh
#
# Totalmente automático: não pergunta nada. Instala o LEGIS, a rádio da Câmara, a transcrição e as
# legendas, e a IA local se a máquina tiver 8 GB de RAM. A cidade é escolhida no primeiro acesso ao
# painel do presidente (os vereadores vêm do TSE). Para escolher na instalação, use --perguntar
# (sudo bash instalar-legis.sh --perguntar) ou passe as respostas como variáveis:
#   UF=ma MUNICIPIO="Tuntum"   estado e município (vereadores eleitos do TSE, com fotos; população do IBGE)
#   NOME=tuntum                nome curto: https://tuntum.local na rede e https://tuntum.<tailnet>.ts.net na internet
#   TRANSCRICAO=s IA=n         transcrição e legendas, IA local (padrão: s e automático). A rádio vem sempre.
#   JITSI=s                    videoconferência própria da Câmara (padrão: sim com 4 GB de RAM)
#   YOUTUBE_CHAVE=xxxx-...     chave de transmissão do YouTube (YouTube Studio → Transmitir ao vivo)
#   YOUTUBE_LINK=https://...   link público da live (ex.: https://www.youtube.com/@suacamara/live)
#   TS_AUTHKEY=tskey-auth-...  publica na internet pelo Tailscale (opcional)
#   SEM_HOSTNAME=1             não troca o nome da máquina
#   DEB=/caminho/legis.deb     usa este pacote em vez de baixar a última versão
#
# Qualquer cidade do Brasil a partir do modelo (cidades/LEIA-ME.md), sem gerar pacote nenhum:
#   sudo bash instalar-legis.sh --modelo camara.json
#   sudo bash instalar-legis.sh --modelo https://raw.githubusercontent.com/<repo>/main/cidades/<cidade>/camara.json
set -euo pipefail

REPO="gilliardleda2018/parlatorio_legis"
CHAVE_ASSINATURA=""  # preenchida na publicação
AQUI="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || pwd)"
TTY=/dev/tty
VERDE=$'\e[32m'; NEGRITO=$'\e[1m'; FIM=$'\e[0m'
conferir_assinatura() {  # arquivo, assinatura (base64): Ed25519 com a CHAVE_ASSINATURA (igual a packaging/assinatura.sh)
  local d ok=0; d=$(mktemp -d)
  printf -- '-----BEGIN PUBLIC KEY-----\n%s\n-----END PUBLIC KEY-----\n' "$CHAVE_ASSINATURA" > "$d/pub.pem"
  base64 -d "$2" > "$d/sig" 2>/dev/null || ok=1
  [ "$ok" = 0 ] && openssl pkeyutl -verify -rawin -pubin -inkey "$d/pub.pem" -in "$1" -sigfile "$d/sig" >/dev/null 2>&1 || ok=1
  rm -rf "$d"; return $ok
}
PERGUNTAR=0
NOME_DADO="${NOME:-}"
MODELO=""
INICIO=$(date +%s)
while [ $# -gt 0 ]; do
  case "$1" in
    --perguntar) PERGUNTAR=1; shift ;;
    --modelo) MODELO="${2:?Informe o modelo: --modelo camara.json (ou https://…/camara.json)}"; shift 2 ;;
    -h|--help) sed -n '2,27p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Opção desconhecida: $1 (use --perguntar, --modelo ou --help)"; exit 1 ;;
  esac
done

[ "$(id -u)" = 0 ] || { echo "Rode como administrador: sudo bash $0   (sem sudo, com a senha de root: su -c 'bash $0')"; exit 1; }
# trava: esta máquina já roda o LEGIS em Docker (ex.: o servidor de desenvolvimento ou de outra instalação)
if [ "${FORCAR:-0}" != 1 ] && command -v docker >/dev/null && \
   docker ps --format '{{.Names}} {{.Image}}' 2>/dev/null | grep -qi parlatorio; then
  echo "Esta máquina ($(hostname)) já roda o LEGIS em Docker: instalar o pacote aqui criaria um segundo LEGIS"
  echo "e trocaria o nome da máquina. Rode este comando no servidor da Câmara. (Para forçar: FORCAR=1)"
  exit 1
fi
. /etc/os-release
case "${ID:-}:${VERSION_ID:-}" in
  debian:12|debian:13|ubuntu:24.04|ubuntu:24.10|ubuntu:25.04) ;;
  *) echo "Aviso: testado em Debian 12/13 e Ubuntu 24.04; este é ${PRETTY_NAME:-desconhecido}. Continuando." ;;
esac
tem_tty() { [ "$PERGUNTAR" = 1 ] && [ -r "$TTY" ] && { : < "$TTY"; } 2>/dev/null; }
perguntar() {  # perguntar VARIAVEL "texto" [padrão] — lê do terminal mesmo com "curl | sudo bash"
  local atual="${!1:-}"
  if [ -z "${!1+x}" ] && tem_tty; then
    read -rp "$2${3:+ [$3]}: " atual < "$TTY" || true
  fi
  printf -v "$1" '%s' "${atual:-${3:-}}"
}
sim() { case "${1,,}" in 1|s|sim|y|yes|true) return 0 ;; *) return 1 ;; esac; }
slug() { python3 -c "import re,sys,unicodedata as u; t=''.join(c for c in u.normalize('NFD',sys.argv[1]) if u.category(c)!='Mn').lower(); print(re.sub(r'[^a-z0-9]+','-',t).strip('-'))" "$1"; }

# IP desta máquina na rede da Câmara: o da rota de saída (sem Docker, Tailscale nem loopback)
ip_da_maquina() {
  local ip
  ip=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit }}')
  [ -n "$ip" ] || ip=$(ip -4 -o addr show scope global 2>/dev/null \
    | awk '$2 !~ /^(docker|br-|veth|tailscale|lo)/ { split($4, a, "/"); print a[1]; exit }')
  [ -n "$ip" ] || ip=$(hostname -I 2>/dev/null | awk '{print $1}')
  printf '%s' "$ip"
}

echo "${NEGRITO}== LEGIS — Sistema de Gestão Parlamentar: instalação ==${FIM}"
# ---- antes de tudo: o IP da máquina. Todo endereço que a instalação mostra sai dele (o nome .local depende do
# avahi e do nome da máquina; o IP funciona em qualquer aparelho da rede)
IP=$(ip_da_maquina)
if [ -z "$IP" ]; then
  echo "Esta máquina não tem IP na rede (cabo ou Wi-Fi desconectado?). Conecte e rode de novo."; exit 1
fi
echo "Servidor: ${NEGRITO}$IP${FIM} (máquina $(hostname))"
export DEBIAN_FRONTEND=noninteractive

# ---- checagem antes de começar: o que faltar aparece agora, não no meio da instalação
AVISOS=()
LIVRE_GB=$(df -Pk / | awk 'NR==2 {printf "%d", $4/1024/1024}')
[ "${LIVRE_GB:-0}" -ge 4 ] || { echo "Espaço livre em / insuficiente: ${LIVRE_GB} GB (o LEGIS precisa de pelo menos 4 GB; com IA, 10 GB)."; exit 1; }
[ "${LIVRE_GB:-0}" -ge 10 ] || AVISOS+=("pouco espaço em disco (${LIVRE_GB} GB): a IA local fica de fora se faltar")
for alvo in github.com servicodados.ibge.gov.br; do
  curl -fsS -m 8 -o /dev/null "https://$alvo" 2>/dev/null || getent hosts "$alvo" >/dev/null || AVISOS+=("sem acesso a $alvo")
done
for porta in 80 443; do
  if ss -ltnH 2>/dev/null | awk '{print $4}' | grep -qE "(^|:)$porta\$" && ! [ -f /etc/legis/legis.env ]; then
    AVISOS+=("porta $porta já está em uso: o LEGIS procurará uma alternativa livre")
  fi
done
[ ${#AVISOS[@]} -eq 0 ] || printf '  Aviso: %s\n' "${AVISOS[@]}"

# lista de pacotes: só atualiza se tiver mais de 6 horas (reinstalar ou atualizar fica bem mais rápido)
if [ -z "$(find /var/lib/apt/lists -maxdepth 1 -name '*Packages*' -mmin -360 2>/dev/null | head -1)" ]; then
  echo "Atualizando a lista de pacotes..."
  apt-get update -q >/dev/null
fi
apt-get install -y -q ca-certificates curl python3 debconf >/dev/null

# ---- modelo da cidade: estado, município, nome e preferências já vêm escritos (nenhuma pergunta)
if [ -n "$MODELO" ]; then
  MODELO_DIR=$(mktemp -d)
  if [[ "$MODELO" =~ ^https:// ]]; then
    curl -fsSL --max-filesize 200000 -o "$MODELO_DIR/camara.json" "$MODELO" || { echo "Não consegui baixar o modelo: $MODELO"; exit 1; }
    MODELO_BASE="${MODELO%/*}"
  else
    [ -f "$MODELO" ] || { echo "Modelo não encontrado: $MODELO"; exit 1; }
    cp "$MODELO" "$MODELO_DIR/camara.json"
    MODELO_BASE="$(cd "$(dirname "$MODELO")" && pwd)"
  fi
  VARS_MODELO=$(python3 - "$MODELO_DIR/camara.json" <<'PY'
import json, re, shlex, sys
try:
    m = json.load(open(sys.argv[1], encoding="utf-8"))
except (OSError, ValueError) as e:
    sys.exit(f"Modelo inválido (JSON): {e}")
uf, mun = str(m.get("uf", "")).strip().lower(), " ".join(str(m.get("municipio", "")).split())
if not re.fullmatch(r"[a-z]{2}", uf) or not mun or not all(c.isalnum() or c in " .-'" for c in mun):
    sys.exit("Modelo inválido: informe uf (sigla) e municipio (só letras, números, espaço e . - ').")
nome = re.sub(r"[^a-z0-9-]", "", str(m.get("nome", "")).lower())
brasao = str(m.get("brasao", "")).strip()
if brasao and (brasao != brasao.split("/")[-1] or brasao.startswith(".") or not re.fullmatch(r"[\w.-]+", brasao)):
    sys.exit("Modelo inválido: brasao deve ser só o nome do arquivo ao lado do camara.json.")
rec, pv = m.get("recursos") or {}, m.get("plenarioVirtual") or {}
sn = {"sim": "s", "nao": "n"}
saida = {"M_UF": uf, "M_MUNICIPIO": mun, "M_NOME": nome, "M_BRASAO": brasao,
         "M_YT": str((m.get("youtube") or {}).get("link", "")),
         "M_TRANSCRICAO": sn.get(rec.get("transcricao"), ""), "M_IA": sn.get(rec.get("ia"), ""),
         "M_JITSI": "s" if pv.get("ligado", True) and pv.get("videoconferencia", "propria") == "propria" else "n"}
print("\n".join(f"{k}={shlex.quote(v)}" for k, v in saida.items()))
PY
) || exit 1
  eval "$VARS_MODELO"   # só atribuições (shlex.quote)
  if [ -n "$M_BRASAO" ]; then
    if [[ "$MODELO_BASE" =~ ^https:// ]]; then
      curl -fsSL --max-filesize 1500000 -o "$MODELO_DIR/$M_BRASAO" "$MODELO_BASE/$M_BRASAO" || echo "  Aviso: não consegui baixar o brasão $M_BRASAO"
    else
      cp "$MODELO_BASE/$M_BRASAO" "$MODELO_DIR/$M_BRASAO" 2>/dev/null || echo "  Aviso: brasão $M_BRASAO não encontrado ao lado do modelo"
    fi
  fi
  : "${UF:=$M_UF}" "${MUNICIPIO:=$M_MUNICIPIO}"
  [ -n "$NOME_DADO" ] || { [ -n "$M_NOME" ] && NOME="$M_NOME" && NOME_DADO="$M_NOME"; }
  [ -n "${YOUTUBE_LINK:-}" ] || YOUTUBE_LINK="$M_YT"
  [ -n "${TRANSCRICAO:-}" ] || { [ -n "$M_TRANSCRICAO" ] && TRANSCRICAO="$M_TRANSCRICAO"; }
  [ -n "${IA:-}" ] || { [ -n "$M_IA" ] && IA="$M_IA"; }
  [ -n "${JITSI:-}" ] || JITSI="$M_JITSI"
  install -d -m 0755 /etc/legis/modelo
  cp "$MODELO_DIR"/* /etc/legis/modelo/   # o postinst confere o modelo completo e o servidor aplica na 1ª partida
  echo "  ${VERDE}✔${FIM} modelo da cidade: $MUNICIPIO/${UF^^}"
fi

# ---- perguntas
if tem_tty; then
  echo
  echo "Estado e município: o LEGIS busca no TSE os vereadores eleitos (nome, partido e foto)."
  echo "Pode deixar em branco: o painel do presidente pergunta a cidade no primeiro acesso."
fi
perguntar UF "Estado (sigla, ex.: MA)"
UF="$(echo "$UF" | tr 'A-Z' 'a-z' | tr -cd 'a-z')"
MUNICIPIO_OK=""
if [ -n "$UF" ]; then
  perguntar MUNICIPIO "Município"
  if [ -n "${MUNICIPIO:-}" ]; then
    MUNICIPIO_OK=$(python3 - "$UF" "$MUNICIPIO" <<'PY' || true
import json, sys, unicodedata, urllib.request
s = lambda t: "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn").lower().strip()
try:
    lista = json.load(urllib.request.urlopen(f"https://servicodados.ibge.gov.br/api/v1/localidades/estados/{sys.argv[1]}/municipios", timeout=20))
except Exception:
    print(sys.argv[2]); sys.exit()
achado = next((m["nome"] for m in lista if s(m["nome"]) == s(sys.argv[2])), "")
parecidos = [m["nome"] for m in lista if s(sys.argv[2])[:4] in s(m["nome"])][:6]
print(achado or ("?" + ", ".join(parecidos)))
PY
)
    if [ "${MUNICIPIO_OK:0:1}" = "?" ]; then
      echo "  Não encontrei \"$MUNICIPIO\" em ${UF^^} no IBGE."
      [ -n "${MUNICIPIO_OK:1}" ] && echo "  Parecidos: ${MUNICIPIO_OK:1}"
      echo "  Deixando em branco: escolha a cidade no painel do presidente depois."
      MUNICIPIO=""
    else
      MUNICIPIO="$MUNICIPIO_OK"
      echo "  ${VERDE}✔${FIM} $MUNICIPIO/${UF^^}"
    fi
  fi
fi
MUNICIPIO="${MUNICIPIO:-}"
[ -n "$MUNICIPIO" ] || UF=""
perguntar NOME "Nome curto do endereço (letras minúsculas)" "$(slug "${MUNICIPIO:-legis}")"
NOME="$(slug "$NOME")"; NOME="${NOME:-legis}"
MEMORIA_GB=$(awk '/MemTotal/ {printf "%d", $2/1024/1024 + 0.5}' /proc/meminfo)
RADIO="${RADIO:-s}"   # a rádio da Câmara vem sempre com o pacote
perguntar TRANSCRICAO "Transcrição dos discursos e legendas ao vivo, cerca de 600 MB? (s/n)" "s"
perguntar IA "IA local (ata, perguntas, assistente), precisa de 8 GB de RAM — esta máquina tem ${MEMORIA_GB} GB? (s/n)" "$([ "$MEMORIA_GB" -ge 7 ] && echo s || echo n)"
perguntar JITSI "Servidor de videoconferência próprio (Jitsi), para a sessão híbrida? (s/n)" "$([ "$MEMORIA_GB" -ge 4 ] && echo s || echo n)"
if [ -z "${YOUTUBE_CHAVE+x}" ] && tem_tty; then
  echo "Chave de transmissão do YouTube (YouTube Studio → Criar → Transmitir ao vivo → Stream), opcional."
  read -rsp "Cole a chave ou aperte Enter para configurar depois no painel: " YOUTUBE_CHAVE < "$TTY" || true; echo
fi
YOUTUBE_CHAVE="${YOUTUBE_CHAVE:-}"
perguntar YOUTUBE_LINK "Link público da live no YouTube (opcional)" ""
if [ -n "${YOUTUBE_LINK:-}" ] && { [[ "$YOUTUBE_LINK" == *$'\n'* ]] || ! LC_ALL=C grep -qxE 'https://[A-Za-z0-9./?=_@%&:+~#-]+' <<<"$YOUTUBE_LINK"; }; then
  echo "Link do YouTube inválido (deve começar com https:// e não ter espaços nem ; \$ \` aspas): $YOUTUBE_LINK"; exit 1
fi
if [ -z "${TS_AUTHKEY+x}" ] && tem_tty; then
  echo "Chave do Tailscale para publicar na internet sem abrir portas (opcional)."
  read -rsp "Cole a chave (tskey-auth-...) ou aperte Enter para pular: " TS_AUTHKEY < "$TTY" || true; echo
fi
TS_AUTHKEY="${TS_AUTHKEY:-}"

# ---- pacote .deb: o do lado deste script, DEB=…, ou a última versão publicada (com o SHA-256 conferido)
VOLTAR=()   # voltar para uma versão mais antiga só quando a pessoa escolheu o pacote (DEB=…)
if [ -n "${DEB:-}" ]; then
  VOLTAR=(--allow-downgrades)
else
  DEB=$(ls -t "$AQUI"/legis*_all.deb 2>/dev/null | head -1 || true)   # legis_… ou o pacote de uma Câmara (legis-tuntum_…)
  # pacote esquecido ao lado do instalador, mais antigo que o instalado: ignora e baixa a última versão
  INSTALADA=$(dpkg-query -W -f='${Version}' legis 2>/dev/null || true)
  if [ -n "$DEB" ] && [ -n "$INSTALADA" ] && dpkg --compare-versions "$(dpkg-deb -f "$DEB" Version 2>/dev/null || echo 0)" lt "$INSTALADA"; then
    echo "  Ignorando $(basename "$DEB"): é mais antigo que o LEGIS instalado ($INSTALADA)."
    DEB=""
  fi
fi
if [ -z "$DEB" ]; then
  echo "Baixando a última versão do LEGIS..."
  TMP=$(mktemp -d)
  # nome e endereço vêm da API: o "+" da versão aparece como %2B no endereço, mas o .sha256 usa o nome real
  read -r NOME_DEB URL < <(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" | python3 -c \
    "import json,sys; a=next(a for a in json.load(sys.stdin)['assets'] if a['name'].endswith('_all.deb')); print(a['name'], a['browser_download_url'])")
  [ -n "${URL:-}" ] || { echo "Não encontrei o pacote na última versão do GitHub."; exit 1; }
  curl -fsSL -o "$TMP/$NOME_DEB" "$URL"
  DEB="$TMP/$NOME_DEB"
  if curl -fsSL -o "$DEB.sha256" "$URL.sha256" 2>/dev/null; then
    if [ -n "$CHAVE_ASSINATURA" ] && [ "${LEGIS_SEM_CONFERIR:-0}" != "1" ]; then
      # pacote assinado pela Aggilli (packaging/assinatura.sh): .sha256 trocado na release não passa
      curl -fsSL -o "$DEB.sha256.sig" "$URL.sha256.sig" 2>/dev/null || { echo "Sem a assinatura do pacote (.sha256.sig): instalação recusada."; exit 1; }
      conferir_assinatura "$DEB.sha256" "$DEB.sha256.sig" || { echo "A assinatura do pacote não confere: instalação recusada."; exit 1; }
      echo "  ${VERDE}✔${FIM} assinatura da Aggilli conferida"
    fi
    (cd "$TMP" && sha256sum -c "$(basename "$DEB").sha256" >/dev/null) || { echo "O arquivo baixado não confere (SHA-256). Tente de novo."; exit 1; }
    echo "  ${VERDE}✔${FIM} $(basename "$DEB") (SHA-256 conferido)"
  elif [ "${LEGIS_SEM_CONFERIR:-0}" = "1" ]; then
    echo "  Aviso: sem o .sha256 da versão; seguindo SEM conferir o pacote (LEGIS_SEM_CONFERIR=1)."
  else
    echo "Não consegui baixar o .sha256 do pacote para conferir o download. Tente de novo"
    echo "(ou, por sua conta e risco, rode com LEGIS_SEM_CONFERIR=1 para instalar sem conferir)."
    exit 1
  fi
fi
[ -f "$DEB" ] || { echo "Pacote não encontrado: $DEB"; exit 1; }
DEB="$(cd "$(dirname "$DEB")" && pwd)/$(basename "$DEB")"
chmod 644 "$DEB"
CIDADE_PACOTE=$(dpkg-deb -f "$DEB" X-Legis-Cidade 2>/dev/null || true)
if [ -n "$CIDADE_PACOTE" ]; then   # pacote personalizado: município, Câmara, brasão e vereadores já vêm dentro
  if [ -z "$NOME_DADO" ]; then NOME=$(basename "$DEB"); NOME=${NOME#legis-}; NOME=${NOME%%_*}; fi
fi
ROTULO="${CIDADE_PACOTE:-${MUNICIPIO:+$MUNICIPIO/${UF^^}}}"
ok() { sim "$1" && echo "sim" || echo "não"; }
echo
echo "${NEGRITO}Instalando:${FIM} ${ROTULO:-cidade escolhida no painel do presidente} · rádio: sim · transcrição: $(ok "$TRANSCRICAO") · IA local: $(ok "$IA") (${MEMORIA_GB} GB de RAM) · videoconferência: $(ok "$JITSI") · YouTube: $([ -n "$YOUTUBE_CHAVE" ] && echo "chave configurada" || echo "chave depois, no painel") · internet: $([ -n "$TS_AUTHKEY" ] && echo "Tailscale" || echo "só rede local") · endereço: https://$IP"

# ---- nome: atualização sem pacote de Câmara segue o nome do LEGIS já instalado (não o nome antigo da máquina).
# Pacote de uma Câmara: o nome é o dela, mesmo que a máquina venha de outro teste (ex.: "arame"). O certificado
# se renova sozinho quando o nome muda, sem trocar a autoridade que os aparelhos já instalaram.
if [ -f /etc/legis/legis.env ] && [ -z "$NOME_DADO" ] && [ -z "$CIDADE_PACOTE" ]; then
  NOME=$(grep -E '^LEGIS_NOME=' /etc/legis/legis.env | tail -1 | cut -d= -f2-)
  NOME="${NOME:-$(hostname)}"
fi

# ---- trava: computador de trabalho (área de trabalho gráfica). O LEGIS troca o nome da máquina, ocupa as portas
# 80/443 e liga serviços; num PC de uso pessoal isso é engano quase sempre (o comando foi colado no terminal errado).
# Com terminal, pede para digitar o nome da Câmara; sem terminal, só com FORCAR=1.
area_de_trabalho() {
  # O alvo padrão do systemd não serve de sinal: Debian e Ubuntu Server vêm com graphical.target mesmo sem tela.
  # Conta só o que existe de fato num computador de trabalho: um gerenciador de login gráfico (gdm, lightdm, sddm…)
  # ligado ou uma sessão gráfica aberta agora.
  systemctl is-enabled --quiet display-manager.service 2>/dev/null && return 0
  local dm; dm=$(head -n1 "${LEGIS_ARQ_DM:-/etc/X11/default-display-manager}" 2>/dev/null || true)
  [ -n "$dm" ] && [ -x "$dm" ] && return 0
  loginctl list-sessions --no-legend 2>/dev/null | awk '{print $1}' | while read -r s; do
    loginctl show-session "$s" -p Type --value 2>/dev/null; done | grep -qE '^(x11|wayland|mir)$'
}
# atualização (o LEGIS já está nesta máquina) não pergunta: quem instalou já decidiu
if [ "${FORCAR:-0}" != 1 ] && [ ! -f /etc/legis/legis.env ] && [ "$(hostname)" != "$NOME" ] && area_de_trabalho; then
  echo
  echo "${NEGRITO}ATENÇÃO: esta máquina parece um computador de trabalho${FIM} (tem área de trabalho gráfica)."
  echo "  Máquina: $(hostname)   IP: $IP"
  echo "  Instalar o LEGIS aqui troca o nome dela para \"$NOME\", usa as portas 80/443 e liga serviços."
  echo "  Se você queria instalar no servidor da Câmara, pare agora (Ctrl+C) e rode o comando no terminal DELE."
  if [ -r "$TTY" ] && { : < "$TTY"; } 2>/dev/null; then
    # "Barra do Corda" vale como barra-do-corda
    read -rp "  Para instalar AQUI mesmo, digite o nome da Câmara ($NOME): " CONFIRMA < "$TTY" || CONFIRMA=""
    [ -n "$CONFIRMA" ] && [ "$(slug "$CONFIRMA")" = "$NOME" ] || { echo "Instalação cancelada: o LEGIS não foi instalado e o nome da máquina não mudou."; exit 1; }
  else
    echo "Instalação cancelada: o LEGIS não foi instalado e o nome da máquina não mudou. (Para instalar aqui mesmo: FORCAR=1)"; exit 1
  fi
fi

# ---- nome da máquina: https://NOME.local na rede da Câmara
if [ "${SEM_HOSTNAME:-0}" != "1" ] && [ "$(hostname)" != "$NOME" ]; then
  hostnamectl set-hostname "$NOME" 2>/dev/null || hostname "$NOME" 2>/dev/null || true
  if grep -q '^127\.0\.1\.1' /etc/hosts; then sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t$NOME/" /etc/hosts; else echo -e "127.0.1.1\t$NOME" >> /etc/hosts; fi
  echo "Nome da máquina: $NOME (https://$NOME.local na rede da Câmara)"
fi

# ---- respostas do instalador e pacotes escolhidos
debconf-set-selections <<EOF
legis legis/uf string $UF
legis legis/municipio string $MUNICIPIO
legis legis/nome string $NOME
legis legis/radio boolean $(sim "$RADIO" && echo true || echo false)
legis legis/transcricao boolean $(sim "$TRANSCRICAO" && echo true || echo false)
legis legis/ia boolean $(sim "$IA" && echo true || echo false)
legis legis/jitsi boolean $(sim "$JITSI" && echo true || echo false)
legis legis/youtube_chave password $YOUTUBE_CHAVE
legis legis/youtube_link string ${YOUTUBE_LINK:-}
legis legis/tailscale_chave password $TS_AUTHKEY
EOF
# O pacote completo: Docker sempre (videoconferência, IA e internet rodam em contêiner), já ligado e respondendo
# ANTES do LEGIS, porque o pacote começa a instalar esses extras assim que entra. Não mexe num Docker já instalado.
if ! command -v docker >/dev/null; then
  DOCKER=(docker.io)
  for p in docker-cli docker-compose; do   # no Debian 13 o comando docker fica em docker-cli
    apt-cache show "$p" >/dev/null 2>&1 && DOCKER+=("$p")
  done
  echo "Instalando o Docker (${DOCKER[*]})..."
  apt-get install -y -q --no-install-recommends "${DOCKER[@]}" iptables 2>&1 | grep -vE "^(Selecting|Preparing|Unpacking|Setting up|Processing|\(Reading)" || true
  command -v docker >/dev/null || { echo "Não consegui instalar o Docker (veja as mensagens acima)."; exit 1; }
fi
if [ -d /run/systemd/system ]; then
  systemctl enable --now docker.socket docker.service >/dev/null 2>&1 || true
  for _ in $(seq 1 30); do docker info >/dev/null 2>&1 && break; sleep 2; done
  docker info >/dev/null 2>&1 && echo "  ${VERDE}✔${FIM} Docker ligado" \
    || echo "  Aviso: o Docker não respondeu; videoconferência, IA e internet tentam de novo com  sudo legis extras"
fi
EXTRAS=(avahi-daemon python3-venv certbot)
echo "Instalando o LEGIS e ${EXTRAS[*]} (alguns minutos)..."
REINSTALAR=()   # mesma versão já instalada: roda a configuração de novo (rodar o instalador outra vez conserta)
[ "$(dpkg-query -W -f='${Version}' "$(dpkg-deb -f "$DEB" Package)" 2>/dev/null)" = "$(dpkg-deb -f "$DEB" Version)" ] && REINSTALAR=(--reinstall)
apt-get install -y -q --no-install-recommends "${VOLTAR[@]}" "${REINSTALAR[@]}" "$DEB" "${EXTRAS[@]}" 2>&1 | grep -vE "^(Selecting|Preparing|Unpacking|Setting up|Processing|\(Reading)" || true
dpkg -s legis 2>/dev/null | grep -q '^Status: install ok installed' || { echo "A instalação do pacote falhou (veja as mensagens acima)."; exit 1; }
# a versão instalada tem de ser a do pacote baixado (antes, uma recusa do apt passava como "instalado")
[ "$(dpkg-query -W -f='${Version}' legis 2>/dev/null)" = "$(dpkg-deb -f "$DEB" Version)" ] || {
  echo "A instalação do pacote falhou: continua a versão $(dpkg-query -W -f='${Version}' legis) (veja as mensagens acima)."; exit 1; }
unset TS_AUTHKEY YOUTUBE_CHAVE

echo
echo "${VERDE}${NEGRITO}✔ LEGIS instalado em $(( ($(date +%s) - INICIO) / 60 )) min $(( ($(date +%s) - INICIO) % 60 )) s.${FIM}"
P_HTTPS=$(grep -E '^PORTA_HTTPS=' /etc/legis/legis.env 2>/dev/null | cut -d= -f2-); P_HTTP=$(grep -E '^PORTA=' /etc/legis/legis.env 2>/dev/null | cut -d= -f2-)
SUF=""; [ "${P_HTTPS:-443}" = 443 ] || SUF=":$P_HTTPS"
HSUF=""; [ "${P_HTTP:-80}" = 80 ] || HSUF=":$P_HTTP"
# endereço com cadeado (certificado Let's Encrypt tirado em segundo plano): nenhum aparelho instala nada
L_NOME=$(grep -E '^LEGIS_NOME=' /etc/legis/legis.env 2>/dev/null | tail -1 | cut -d= -f2-)
L_DOM=$(awk '/^LEGIS_DOMINIO=/ {sub(/^[^=]*=/, ""); valor=$0} END {print valor}' /etc/legis/legis.env)
echo
if [ -n "$L_NOME" ] && [ "${LEGIS_DOMINIO:-1}" != 0 ] && [ "${L_DOM:-1}" != 0 ]; then
  echo "  ${NEGRITO}Abra no navegador:  https://$L_NOME.local.aggillintelligence.com.br$SUF${FIM}"
  echo "  Com cadeado em qualquer celular ou computador da rede da Câmara: nenhum aparelho precisa instalar nada."
  echo "  (fica pronto em uns 2 minutos; antes disso, ou sem internet: https://$IP$SUF)"
else
  echo "  ${NEGRITO}Abra no navegador:  https://$IP$SUF${FIM}   (também https://$NOME.local$SUF)"
  echo "  1º acesso em cada aparelho:  http://$IP$HSUF/certificado"
  echo
  echo "  Certificado dos aparelhos sem internet (pendrive): sudo legis certificado"
fi
[ -n "$MUNICIPIO" ] || [ -n "$CIDADE_PACOTE" ] || echo "  No primeiro acesso ao painel do presidente, escolha a cidade: os vereadores vêm do TSE."
echo "  Transcrição, IA, videoconferência e internet continuam instalando em segundo plano: acompanhe com  sudo legis estado"
