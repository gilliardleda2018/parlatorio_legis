# Usuários do LEGIS geridos pelo Controle Aggilli

O Controle (controle.aggillintelligence.com.br › **Usuários e acesso › Ecossistema**) administra os acessos do LEGIS
pelo protocolo assinado **aggilli-ecossistema-v1**, o mesmo do Pulse, Obras, MG, Orquestra, Chat, Conecta, Mis Kids e
Becca. Código: [`server/ecossistema.py`](../server/ecossistema.py) (rotas e regras) e [`server/ed25519.py`](../server/ed25519.py)
(conferência da assinatura em Python puro: o LEGIS continua só com a biblioteca padrão).

**Desligado por padrão.** Sem a variável `CONTROLE_ECOSSISTEMA_CHAVE`, todas as rotas `/v1/ecossistema/...` respondem 404
e nada muda na Câmara.

## Quem são os "usuários" no LEGIS

O LEGIS não tem e-mail nem senha: cada acesso entra com um **PIN**. Cada instalação é **uma Câmara**, então há uma
organização só.

| Protocolo | No LEGIS |
|---|---|
| organização `1` | a Câmara desta instalação (`nome` = nome da Casa em Configurações) |
| usuário `presidente`, perfil `admin` | o painel da Presidência (conta única; é quem conduz a sessão) |
| usuário `<id do parlamentar>`, perfil `parlamentar` ou `lider` | cada vereador(a); `lider` = líder de bancada |
| "senha temporária" | PIN novo de **8 dígitos**, devolvido uma única vez; troca obrigatória no 1º acesso |
| `email` | o e-mail que o Controle informou ao criar (guardado só no servidor) ou, sem ele, o nome |

Os ids de usuário são **texto** (`presidente` ou o id do LEGIS, ex. `9ac8c192`); a organização é o inteiro `1`.

## Rotas

Base: `<URL da Câmara>/v1/ecossistema/...` (o Controle monta `URL + '/v1' + caminho`).

| Método e caminho | O que faz no LEGIS |
|---|---|
| `GET /ecossistema/perfis` | `admin`, `lider`, `parlamentar` |
| `GET /ecossistema/organizacoes` | a Câmara, com o número de acessos ativos e a situação de suspensão |
| `POST /ecossistema/organizacoes/1/suspender` `{"motivo"}` | suspende a Câmara por inadimplência (5–300 caracteres; 409 se já suspensa ou agendada). Com o plenário em curso responde `suspensa: false`, `suspensao_agendada: true` e `suspensao_limite` (veja abaixo) |
| `POST /ecossistema/organizacoes/1/reativar` `{"motivo"?}` | devolve o acesso ou cancela a suspensão agendada (409 se não há nenhuma). `motivo` opcional vai para a auditoria |
| `GET /ecossistema/organizacoes/1/usuarios` | a Presidência e todos os parlamentares |
| `POST /ecossistema/organizacoes/1/usuarios` `{email, nome, perfil, partido?}` | cadastra um parlamentar e devolve o PIN (201). `email` é opcional. Nome ou e-mail repetido → 409. `perfil: admin` → 409 (a Presidência já existe e é única) |
| `PATCH .../usuarios/{id}` `{perfil}` | `parlamentar` ↔ `lider` |
| `POST .../usuarios/{id}/bloquear` | o parlamentar não entra mais e as sessões abertas dele caem |
| `POST .../usuarios/{id}/liberar` | devolve o acesso (o PIN continua o mesmo) |
| `POST .../usuarios/{id}/senha` | PIN novo (uma vez), troca obrigatória, derruba as sessões abertas |
| `DELETE .../usuarios/{id}` | exclui o parlamentar, como o botão do painel (409 se está com a palavra) |

Erros: `401` assinatura, janela de 2 minutos ou nonce repetido; `404` inexistente (ou sem chave); `409` regra; `422` dados
inválidos; `413` corpo acima de 16 KiB. Corpo `{"detail": "..."}` em português.

## Regras

- **A Presidência é o único administrador**: bloquear, rebaixar ou excluir o `presidente` → 409. Dá para redefinir o
  PIN dela (o PIN novo vale mais que o `PIN_PRESIDENTE` da instalação e precisa ser trocado no 1º acesso).
- **PINs nunca guardados em claro.** O PIN temporário só aparece na resposta ao Controle; no LEGIS fica o hash
  (PBKDF2). Por isso ele não aparece na lista de "PINs iniciais" do painel da Presidência.
- **Auditoria:** toda ação entra no registro encadeado por hash (`/verificar`) com autor `controle:<ator>` e ação
  `ecossistema.criar`, `.perfil`, `.bloquear`, `.liberar`, `.redefinirPin`, `.excluir`, `.suspender`, `.reativar`
  (com alvo, nome e motivo). Nunca o PIN.
- **Assinatura:** Ed25519 da mensagem
  `aggilli-ecossistema-v1\n<id do sistema>\n<MÉTODO>\n<caminho desde /ecossistema, com ?query>\n<data unix>\n<nonce>\n<ator>\n<sha256 do corpo>`,
  cabeçalhos `X-Aggilli-Data`, `X-Aggilli-Nonce`, `X-Aggilli-Ator`, `X-Aggilli-Assinatura`. Cada nonce vale uma vez
  (tabela `ecossistema_nonces`, limpa após 10 minutos).

## Suspensão por inadimplência

**Se o plenário estiver em curso**, a suspensão não corta nada na hora: ela fica **agendada** e passa a valer quando a
Presidência encerrar a sessão. Conta como sessão em curso: presença registrada, alguém na tribuna ou votação aberta.
Assim uma votação nunca é interrompida e a sessão não corre risco de ser anulada. Enquanto está agendada, tudo funciona
normalmente; o Controle vê `suspensao_agendada: true`. Se a sessão não for encerrada em 12 horas
(`ECOSSISTEMA_LIMITE_SUSPENSAO_AGENDADA`, em segundos), a suspensão passa a valer mesmo assim. A efetivação entra na
auditoria como `ecossistema.suspensao_efetivada`. Reativar antes disso cancela a suspensão agendada.

Enquanto a Câmara estiver suspensa:

- ninguém entra: nem a Presidência, nem os parlamentares. Com o PIN **certo**, a tela de login mostra
  **"Acesso suspenso por pendência financeira; fale com a Aggilli."** (PIN errado continua "PIN incorreto", para não
  anunciar a situação a quem não tem acesso);
- as sessões abertas param: o painel e o celular dos parlamentares recebem o mesmo aviso em qualquer ação (votar,
  inscrever-se, presença, troca de PIN) e ao recarregar;
- **nada é apagado**: parlamentares, PINs, pauta, votações, atas, gravações e a sessão em andamento ficam como estão.
  As telas públicas (telão, portal, transparência, rádio) continuam no ar, mostrando o último estado;
- ao **reativar**, tudo volta exatamente como antes, inclusive os logins que estavam abertos (se não expiraram).

O que não para: tarefas automáticas do servidor (backup diário, apuração de sessão virtual cujo prazo vencer durante a
suspensão, rádio).

## Configurar uma Câmara

1. Pôr a chave pública do ecossistema (a do Controle, Ed25519 em base64url) no arquivo de ambiente e reiniciar:
   - pacote `.deb`: `/etc/legis/legis.env` → `CONTROLE_ECOSSISTEMA_CHAVE=...` e `sudo systemctl restart legis`;
   - AWS (`deploy/aws`): `/etc/parlatorio.env` e `sudo systemctl restart parlatorio`;
   - Docker: variável no `docker-compose.override.yml`.
2. (Só quando o Controle gerir mais de uma Câmara) `LEGIS_ECOSSISTEMA_ID=legis-<cidade>` — veja abaixo.
3. No Controle, a URL HTTPS pública da Câmara (sem `/v1`).

## Como o Controle alcança cada Câmara

Cada Câmara é uma instalação separada, então o Controle precisa de **uma URL HTTPS pública por Câmara**, alcançável da
internet (o Controle recusa URL sem HTTPS):

| Onde roda | URL para o Controle |
|---|---|
| AWS/EC2 com Caddy (`deploy/aws`, ex.: legis.aggillintelligence.com.br) | `https://legis.aggillintelligence.com.br` (o Caddy já encaminha tudo, `/v1` inclusive) |
| Servidor na Câmara publicado pelo **Tailscale Funnel** | `https://<máquina>.<tailnet>.ts.net` |
| Servidor na Câmara com porta 443 aberta no roteador e domínio próprio | `https://<domínio da Câmara>` |
| Servidor na Câmara **só na rede local** (o padrão do `.deb`) | **não alcançável**: `<nome>.local.aggillintelligence.com.br` aponta para o IP interno da Câmara |

Uma Câmara só na rede local **não pode ser gerida nem suspensa pelo Controle** até ser publicada (Funnel ou porta
aberta). Isso vale também para a suspensão por inadimplência: sem rota da internet até a Câmara, ela não chega.

### Impacto no Controle (várias Câmaras)

Hoje o Controle (aggilli-controle PR #124) conhece um sistema `legis` com **uma** URL (`CONTROLE_ECOSSISTEMA_LEGIS_URL`).
Isso atende uma Câmara (ex.: a instalação da AWS). Para várias:

- cada instalação ganha um id próprio na assinatura, `LEGIS_ECOSSISTEMA_ID=legis-<cidade>` (ex.: `legis-tuntum`).
  Assim um pedido assinado para uma Câmara **não vale em outra** (o nonce é guardado por instalação, então sem isso um
  pedido capturado poderia ser repetido em outra Câmara dentro dos 2 minutos);
- o Controle precisa listar uma entrada por Câmara em `SYSTEMS` (id `legis-<cidade>`, nome "LEGIS — <Câmara>", URL
  própria), por exemplo lendo uma variável `CONTROLE_ECOSSISTEMA_LEGIS_CAMARAS=tuntum=https://...,caxias=https://...`.
  Essa mudança é do repositório aggilli-controle, não deste.

Com uma Câmara só, nada disso é preciso: o padrão é `legis`.

## Testes

`tests/test_ecossistema.py`: vetor do RFC 8032 e conferência cruzada com `cryptography` (se instalado), assinatura
válida/inválida, sistema errado, janela, nonce repetido, corpo e caminho trocados, query assinada, 404 sem chave, cada
rota, Presidência como último administrador, PIN temporário e troca obrigatória, bloqueio derrubando a sessão,
auditoria sem PIN, suspensão bloqueando login e sessões abertas com o aviso, suspensão agendada com o plenário em curso
(a votação segue e o encerramento da sessão a efetiva), reativação devolvendo tudo ou cancelando a agendada e id por Câmara.
