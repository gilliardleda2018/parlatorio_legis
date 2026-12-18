# Mudanças

## Não publicado

### Correções da auditoria de 18/12/2026

- Suspensão por inadimplência com o plenário em curso (presença, tribuna ou votação aberta) fica agendada e só vale
  quando a Presidência encerra a sessão, no máximo 12 h depois (`ECOSSISTEMA_LIMITE_SUSPENSAO_AGENDADA`). O Controle
  recebe `suspensao_agendada`; `reativar` aceita `motivo` e cancela a agendada.
- Votação secreta: a Presidência não pode mais votar por um parlamentar (`votarPor`); cada um vota no próprio aparelho.
- Apuração conforme o Regimento: `cfg.empate` (`rejeita` ou `presidente`, com voto de desempate pedido no painel) e
  `cfg.quorumSimples` (`votos` ou `presenca`), também no modelo da cidade (`regimento.apuracao`). Padrões mantêm o
  comportamento anterior. No plenário virtual, empate com desempate do Presidente leva a matéria à sessão presencial.
- Quórum apurado com o número de membros registrado na abertura da votação, não no encerramento.
- PIN escolhido pelo parlamentar com no mínimo 6 dígitos (`PIN_MINIMO_PARLAMENTAR`); PINs antigos seguem valendo.
- PIN da Presidência vindo do instalador (`PIN_PRESIDENTE`) passa a exigir troca no primeiro acesso.
- Redirecionamento HTTP→HTTPS recusa `Host` inválido (400) e escapa a URL dentro do `<script>`.
- `packaging/painel.py` funciona sem o comando `ip` (os 2 testes de `test_painel` voltam a passar fora do Ubuntu).
- Licença AGPL-3.0 aplicada: `LICENSE`, cabeçalhos SPDX, seção no README, link "Código-fonte (AGPL-3.0)" no rodapé
  público e o texto da licença no `.deb` (`/usr/share/doc/legis/copyright`).
- Tuntum: comentário de "congelada" corrigido (a Câmara é regenerada a cada versão) e `portal.url` fixo.
- CSP sem `'unsafe-inline'`: nonce por resposta nos `<script>` das páginas e os 215 handlers inline (`onclick`,
  `oninput`, `onchange`, `onsubmit`) trocados por `public/eventos.js`. Conferido no Chrome headless: nenhuma violação
  de CSP nem erro de JS no painel, no app do vereador e nas páginas públicas; login, presença, voto e diálogos funcionam.
- VLibras: `vlibras.gov.br/app` redireciona para o espelho oficial no jsDelivr, que a CSP bloqueava (o widget não
  carregava mesmo antes desta mudança). A CSP passa a aceitar só `https://cdn.jsdelivr.net/gh/spbgovbr-vlibras/`.
- Assinatura Ed25519 dos pacotes (`packaging/assinatura.sh`, `packaging/gerar-chave-assinatura.sh`): `.sha256.sig` nas
  releases e conferência nos instaladores quando a chave pública existe.

### Acessos geridos pelo Controle Aggilli (aggilli-ecossistema-v1)

- Novas rotas assinadas `/v1/ecossistema/...` (`server/ecossistema.py`): o Controle lista a Presidência e os
  parlamentares, cadastra parlamentar (PIN de 8 dígitos devolvido uma vez, troca obrigatória), muda `parlamentar` ↔
  `lider`, bloqueia/libera (bloquear derruba as sessões), dá PIN novo e exclui. A Presidência é o único administrador:
  não pode ser bloqueada, rebaixada nem excluída.
- Suspensão da Câmara por inadimplência: ninguém entra (Presidência inclusive) e as sessões abertas param, com o aviso
  "Acesso suspenso por pendência financeira; fale com a Aggilli."; nada é apagado e reativar devolve o acesso anterior.
- Conferência Ed25519 em Python puro (`server/ed25519.py`), sem dependências novas. Janela de 2 minutos, nonce único,
  corpo até 16 KiB. Toda ação entra na auditoria encadeada como `controle:<ator>`, nunca com o PIN.
- Desligado sem `CONTROLE_ECOSSISTEMA_CHAVE` (404 em tudo). `LEGIS_ECOSSISTEMA_ID` dá um id próprio a cada Câmara
  quando o Controle gerir várias.
- `/api/pins-iniciais` deixa de listar PINs que não ficam guardados (os dados pelo Controle).
- Servidor aceita `PATCH` e `DELETE` (só nessas rotas); com HTTPS ativo, pedidos que não são GET seguem com 308.
- Documentação: `docs/ECOSSISTEMA-USUARIOS.md`.
