# Hustlers — Marketplace de Angola (Python / Flask)

Aplicação web modular construída em **Python + Flask + Flask-Blueprints + SQLAlchemy ORM + Flask-WTF + Pillow + Bootstrap 5 + Jinja2**, preparada para o mercado angolano (língua portuguesa, preços em **Kwanza `Kz`**, 18 províncias e modo de poupança de dados).

---

## Estrutura Modular

```text
hustlers_flask/
├── app/
│   ├── __init__.py          # App factory, blueprints, filtros Jinja2, headers de segurança
│   ├── extensions.py        # db (SQLAlchemy), csrf (CSRFProtect), migrate (Flask-Migrate)
│   ├── models.py            # 16 modelos ORM relacionais compatíveis com SQLite e PostgreSQL
│   ├── security.py          # AES-256-GCM KYC, Pillow WebP/EXIF strip, rate limit, RBAC
│   ├── seed.py              # 18 categorias angolanas e bootstrap opcional de admin por env
│   ├── auth/                # Registo, login com bloqueio + TOTP 2FA, recuperação de conta
│   ├── marketplace/         # Catálogo, pesquisa, filtros, paginação, detalhes e CRUD vendedor
│   ├── accounts/            # Perfil, privacidade telefónica, favoritos
│   ├── verification/        # Submissão documental BI/NIF encriptada fora de static/
│   ├── requests/            # Porta de segurança Swipe-to-Confirm, Carrinho, confirmação bilateral
│   ├── chat/                # Conversas privadas ligadas a pedidos, bloqueio
│   ├── reviews/             # Avaliações pós-conclusão bilateral (1–5 estrelas)
│   ├── reports/             # Denúncias de fraude/abuso
│   ├── notifications/       # Centro de notificações
│   ├── admin/               # Painel KPI, KYC auditado, moderação, disputas, auditoria de chat
│   ├── static/              # CSS, JS (Swipe-to-Confirm), imagens locais
│   └── templates/           # Templates Jinja2 + Bootstrap 5 mobile-first
├── config.py                # Configurações development / testing / production
├── migrations/              # Guia Flask-Migrate / Alembic
├── render.yaml              # Blueprint de deploy para o Render
├── requirements.txt         # Dependências Python + Gunicorn
├── run.py                   # Entrada WSGI (`gunicorn run:app`)
└── tests/
    └── test_hustlers.py     # Suite pytest completa
```

---

## Execução Local

```bash
cd hustlers_flask
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python run.py
```

Para executar os testes automatizados:

```bash
pytest -v
```

---

## Configuração do Administrador Inicial

Por segurança, **não existem credenciais administrativas fixas no código**:
1. Defina `ADMIN_EMAIL` e `ADMIN_PASSWORD` nas variáveis de ambiente antes do arranque, **ou**
2. Aceda a `/admin/claim` no primeiro arranque (disponível apenas enquanto não existir nenhum administrador).
3. Após iniciar sessão, ative o **2FA TOTP** diretamente no cabeçalho do painel `/admin/`.

---

## Deploy no Render + Migração para PostgreSQL

1. No painel do Render, crie um novo **Web Service** apontando para o repositório com **Root Directory = `hustlers_flask`** (ou utilize `render.yaml`).
2. **Build Command**: `pip install -r requirements.txt`
3. **Start Command**: `gunicorn run:app`
4. Defina as variáveis de ambiente:
   - `FLASK_ENV=production`
   - `SECRET_KEY` (valor aleatório de 32+ bytes)
   - `DOCUMENT_ENCRYPTION_KEY` (chave dedicada para encriptação AES-256-GCM dos documentos KYC)
   - `DATABASE_URL` (PostgreSQL gerido no Render; `config.py` normaliza `postgres://` para `postgresql://`)
   - `COOKIE_SECURE=true`
5. Para persistência de ficheiros locais no Render, monte um **Persistent Disk** ou adapte `process_and_save_public_image` / `process_and_save_private_kyc` em `app/security.py` para Object Storage (S3/R2).
6. Para gerir migrações em PostgreSQL:
   ```bash
   export FLASK_APP=run.py
   flask db init
   flask db migrate -m "Initial schema"
   flask db upgrade
   ```

---

## Proteção de Dados e Limitações (Lei n.º 22/11 de Angola)

- **Minimização e Encriptação**: Números de NIF/BI são encriptados em repouso (`AES-256-GCM`) e exibidos de forma mascarada; imagens do Bilhete de Identidade são convertidas para JPEG sem metadados EXIF/GPS, encriptadas em ficheiros `.enc` fora de diretórios públicos estáticos e apenas desencriptadas mediante registo em `admin_actions`.
- **Privacidade Telefónica**: Os números de telefone dos vendedores nunca são expostos indiscriminadamente; seguem a definição `show_phone_to` (`public`, `requesters`, `hidden`).
- **Prevenção de Fraude**: O controlo *Swipe-to-Confirm* (com alternativa acessível por teclado/clique) constitui apenas confirmação de leitura de recomendações de segurança pelo comprador — não substitui verificação presencial nem garante legitimidade absoluta de terceiros.
- **Limitações**: O limitador de tentativas por IP usa memória local do processo (em múltiplas réplicas WSGI recomenda-se backend Redis para `rate_limit`), e a recuperação de palavra-passe sem SMTP externo em produção requer integração com serviço de e-mail transacional.
