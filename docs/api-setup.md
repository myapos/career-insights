# API and provider setup

CareerSignal can run locally without third-party API keys. The fictional seed
and the Jobicy and Remote OK job sources do not require accounts. Configure
only the optional services you need; database passwords are separate from
provider credentials. Follow the [quick start](../README.md#quick-start) and
[local database setup](../README.md#local-database) for the application itself.

| Provider | Purpose | What to configure |
| --- | --- | --- |
| [Jooble Greece](#jooble-greece) | Additional Greek job listings | `JOOBLE_GR_API_KEY` |
| [Cloudflare Workers AI](#cloudflare-workers-ai) | Preferred cloud job-search and company-research assistant | `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, free-plan confirmation |
| [OpenRouter](#openrouter) | Assistant provider or rate-limit backup | `OPENROUTER_API_KEY`; optional model |
| [Ollama](#ollama) | Explicitly selected local-server job assistant, research answers, and cover-letter previews | Server URL; choose an installed model in the UI |
| [Google](#google-sign-in) | Sign-in for local candidate profiles and CV import | OAuth client, allowed email, session secret |
| [Tavily and Exa](#tavily-and-exa-company-research) | Optional local company research; live application use is explicitly opt-in | Provider key and live-research flag |

## Prepare your local configuration

1. If you have not already created `.env`, copy `.env.example` to `.env` in
   the repository root. Do not overwrite an existing `.env`: it may contain
   your database credentials and other settings.
2. Obtain credentials for the services you choose below and edit their
   existing entries in `.env`. Leave unused entries blank. Replace example
   values rather than adding duplicate entries.
3. Keep `.env`, keys, client secrets, and session secrets private. Never
   commit them, put them in frontend files, or include them in logs or
   screenshots. Rotate a credential at its provider if exposed.
4. Restart the API after changing `.env`. The
   [development launcher](../README.md#quick-start) loads this file; when
   starting the API directly, use the `uv run --env-file .env` command in
   [individual services](../README.md#starting-and-stopping-individual-services).

Provider interfaces, terms, quotas, and prices can change. Check them before
creating credentials or making requests.

## Jooble Greece

Jooble is optional; without its key, the other configured job sources still
work. The key must be for Greece, not another Jooble country.

1. Open the [Greek Jooble API registration page](https://gr.jooble.org/api/about)
   and register for API access. See the
   [official REST API instructions](https://help.jooble.org/en/support/solutions/articles/60001448238)
   if you need help. Jooble says it emails the key; check your spam folder.
2. Review the registration terms, especially retention and public display,
   before using or publishing results.
3. Put the key in `.env`:

   ```dotenv
   JOOBLE_GR_API_KEY=replace-with-greece-key
   CAREERSIGNAL_JOOBLE_KEYWORDS=FastAPI
   ```

4. Restart the API. Opening Jobs or Market triggers the dashboard's initial
   refresh; alternatively, follow the
   [on-demand ingestion instructions](../README.md#on-demand-provider-ingestion).
   Requests consume Jooble's quota: its documentation currently specifies 100
   requests per day per country key, resetting at midnight UTC. Jooble places
   the key in the request URL, so never share request URLs or logs containing it.

## Ollama

The job assistant, company-research answers, and cover-letter previews can use
an Ollama server directly, independently of Open WebUI and without a
subscription. Set these entries in the ignored `.env`
(add them if your existing file predates Ollama support), then restart the API:

```dotenv
CAREERSIGNAL_OLLAMA_BASE_URL=http://<OLLAMA_HOST>:11434
CAREERSIGNAL_OLLAMA_TIMEOUT_SECONDS=120
```

Replace `<OLLAMA_HOST>` with your trusted server address; do not include
`/v1`, a path, credentials, or query parameters. The timeout is optional,
in seconds, greater than zero and at most 600. From the API host, check
`curl http://<OLLAMA_HOST>:11434/api/tags`. Sign in and open **Settings →
AI provider**, select **Ollama** and a discovered model, and save. In **Job assistant**, approve sending search questions and candidate
job titles to that server. Try a simple skill search, then a role search.
The result reports the provider and model. The list includes only installed
models that Ollama's [`/api/show` capabilities](https://docs.ollama.com/api-reference/show-model-details)
report as supporting both tools and text generation. If a capability check fails or an older server
does not report capabilities, affected models are excluded with a warning;
update Ollama or retry using the refresh icon. Reported support does not
guarantee valid tool calls or accurate results. CareerSignal does not
automatically fall back to a cloud provider.

For **Company research**, first approve the search and sources as usual.
In **Conversation**, approve sending your question and approved source excerpts
to the shared provider. For **Cover-letter
preview**, choose the reviewed profile
fields to share, and approve generation. Drafts require sign-in and a reviewed
profile. Draft edits use the same selection and approval. Changing a
provider or model clears all assistant approvals. Models whose capabilities
cannot be verified are excluded with a warning. Search
and retrieval still require their own provider and source approvals.

Ollama has no authentication by default. Restrict its port with firewall rules
to trusted clients; do not expose it to the public internet. LAN HTTP is not
encrypted. The configured host and network must be trusted with the data sent.
Choose models served locally: an Ollama server can itself be configured to
use remote models, independently of CareerSignal's routing.

## Cloudflare Workers AI

Cloudflare is the preferred assistant provider when configured. The assistant
requires explicit cloud AI consent in the UI for each search capability and
may send questions and candidate job titles to the provider. Do not enter CV
content or personal details in assistant questions.

1. [Sign up or sign in](https://dash.cloudflare.com/sign-up/workers-and-pages)
   and verify that the account uses the standard Workers Free plan **with no
   billing method attached**. Review [Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/):
   usage on other plans may incur charges.
2. In the Cloudflare dashboard, open **Workers AI → Use REST API**. Choose
   **Create a Workers AI API Token**, review and create it, and copy the token.
   Copy the **Account ID** shown on the same page. Cloudflare's
   [REST API guide](https://developers.cloudflare.com/workers-ai/get-started/rest-api/)
   describes the steps; a manually created token needs Workers AI Read and
   Edit permissions for the selected account.
3. Edit `.env`:

   ```dotenv
   CLOUDFLARE_ACCOUNT_ID=replace-with-account-id
   CLOUDFLARE_API_TOKEN=replace-with-api-token
   CAREERSIGNAL_CLOUDFLARE_FREE_PLAN_CONFIRMED=true
   ```

   Set the confirmation to `true` only after verifying the free-plan
   conditions above. It is your attestation, not an automatic billing check.
4. Restart the API and try the **Job assistant** or company-research Q&A with
   explicit cloud consent. Company research tries Cloudflare first when
   configured, otherwise it uses OpenRouter. The
   [assistant documentation](../README.md#job-search-assistant) explains
   job-search routing and data sent. Company-research questions and approved
   source excerpts are sent only after per-question consent; profile data is
   not included. Free allocation is shared with other Workers AI use and does
   not guarantee availability.

## OpenRouter

OpenRouter can run the assistant on its own, serve as a backup for certain
Cloudflare failures, and answer company-research questions when Cloudflare is
rate-limited.

1. Create or sign in to an [OpenRouter account](https://openrouter.ai/).
2. Open [API keys](https://openrouter.ai/keys), create a standard API key,
   name it, and set an appropriate credit limit. Copy the full key when
   offered; consult [OpenRouter authentication](https://openrouter.ai/docs/api/reference/authentication)
   for key management.
3. Edit `.env`:

   ```dotenv
   OPENROUTER_API_KEY=replace-with-openrouter-key
   CAREERSIGNAL_OPENROUTER_MODEL=
   ```

   Leave the model empty for automatic free-model routing, or set an eligible
   `:free` model as described in the
   [assistant documentation](../README.md#job-search-assistant). Review
   provider pricing and account limits; free-model availability can change.
4. Restart the API and try the **Job assistant** or company-research Q&A with
   cloud consent. Company-research answers use the configured `:free` model or
   OpenRouter's automatic free-model router when the model is blank. If both
   providers are configured, Cloudflare is preferred and OpenRouter is used
   only for the documented fallback cases. Returned answers identify their
   actual provider and model.

## Google sign-in

Google sign-in is optional for the fictional demo, but required to save a
local candidate profile and use CV import. Follow the complete
[Google OAuth setup guide](google-sign-in.md): create a Google Cloud project,
configure the consent screen and test user, register the local callback,
create a web OAuth client, and generate a separate session secret. It also
lists the exact `.env` settings, restart steps, and a sign-in check.

## Tavily and Exa company research

These credentials are **not required for ordinary local setup**. Live
application research defaults to dry-run mode and requires
`CAREERSIGNAL_LIVE_RESEARCH_ENABLED=true` and the selected provider's own API key.
Discovery searches the public web without a configured hostname restriction.
The selected provider defaults to
Tavily; set `CAREERSIGNAL_LIVE_RESEARCH_PROVIDER=exa` to use Exa for a new run.
Provider failure never triggers automatic fallback: select Exa separately and
approve its exact query in a new run.

To enable local BYOK company research:

1. Create or sign in to [Tavily](https://app.tavily.com), obtain an API key
   from its dashboard, and check its [credits and pricing](https://docs.tavily.com/documentation/api-credits).
2. Create or sign in to [Exa](https://dashboard.exa.ai/api-keys), create an
   API key in the dashboard, and review its
   [API quickstart](https://docs.exa.ai/reference/api-keys) and current pricing.
3. Edit `.env` with the credential(s) and opt-in
   flag. For example:

   ```dotenv
   TAVILY_API_KEY=replace-with-tavily-key
   EXA_API_KEY=replace-with-exa-key
   CAREERSIGNAL_LIVE_RESEARCH_ENABLED=true
   CAREERSIGNAL_LIVE_RESEARCH_PROVIDER=tavily
   ```

4. Restart the API. Search approval binds to the displayed provider and exact
   query. A separate approval of each displayed URL is required before Exa
   `/contents` is called; the adapter checks URL safety and public DNS
   resolution before retrieval. Tavily uses
   only its approved search snippet as evidence and does not call Extract.
5. Read the [provider compliance notes](PROVIDER_COMPLIANCE.md#tavily-and-exa-company-research)
   before any live run. Keep benchmark results local; provider terms restrict
   sharing some performance information. Requests may consume credits or
   incur charges. Never include candidate information in search queries.
