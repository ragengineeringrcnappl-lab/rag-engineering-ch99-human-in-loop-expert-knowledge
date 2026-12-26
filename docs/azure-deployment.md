# Azure deployment (Chapter_99_Human_In_Loop_Expert_Knowledge)

Template: `deploy/azure/main.bicep`.

Status: the template is validated by `az bicep build` in CI. It has NOT been deployed, because no Azure subscription was connected.

## Azure deployment flag

Deployment is OFF by default (`AZURE_DEPLOYMENT_ENABLED=false` in `.env.example`).
With the flag off, `deploy/azure/deploy.sh` prints a message and changes nothing.

To use it:

1. Copy `deploy/azure/main.parameters.example.json` to `deploy/azure/main.parameters.json`.
   Fill in every `<set-me...>` value. This file holds secrets and is git-ignored. Never commit it.
2. `az login`, then:
   ```bash
   export AZURE_DEPLOYMENT_ENABLED=true
   export AZURE_RESOURCE_GROUP=<rg-name>
   export AZURE_LOCATION=eastus
   export AZURE_DEPLOYMENT_MODE=validate   # or "deploy" to create resources
   bash deploy/azure/deploy.sh
   ```
3. In GitHub, the same flag is the repository variable `AZURE_DEPLOYMENT_ENABLED`. The deploy job
   uses OIDC secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, and the secret
   `AZURE_PARAMETERS_JSON`, with the contents of the parameters file. Variables:
   `AZURE_RESOURCE_GROUP`, `AZURE_LOCATION`, and optionally `AZURE_DEPLOYMENT_MODE`.

The Bicep template is validated in CI with `az bicep build` on every change under `deploy/azure/`.
The Azure OpenAI feature flags (`FF_AZURE_EMBEDDINGS_ENABLED`, `FF_AZURE_CHAT_ENABLED`) are separate.
They default to false in the app, so a deployed app still uses the offline embedder and extractive answers
until they are turned on.
