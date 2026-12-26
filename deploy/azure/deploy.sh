#!/usr/bin/env bash
# Azure deployment for Chapter_99_Human_In_Loop_Expert_Knowledge.
# OFF unless AZURE_DEPLOYMENT_ENABLED=true. With the flag off this script changes nothing.
#
# Required when enabled:
#   AZURE_RESOURCE_GROUP   resource group to create or reuse
#   AZURE_LOCATION         Azure region, e.g. eastus
# Optional:
#   AZURE_DEPLOYMENT_MODE  "validate" (default: what-if validation only) or "deploy"
#   AZURE_PARAMETERS_FILE  parameters file (default: deploy/azure/main.parameters.json)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"

if [[ "${AZURE_DEPLOYMENT_ENABLED:-false}" != "true" ]]; then
  echo "Azure deployment is OFF (AZURE_DEPLOYMENT_ENABLED=${AZURE_DEPLOYMENT_ENABLED:-unset})."
  echo "Nothing was changed. Set AZURE_DEPLOYMENT_ENABLED=true to validate or deploy."
  exit 0
fi

: "${AZURE_RESOURCE_GROUP:?Set AZURE_RESOURCE_GROUP}"
: "${AZURE_LOCATION:?Set AZURE_LOCATION}"
MODE="${AZURE_DEPLOYMENT_MODE:-validate}"
PARAMS="${AZURE_PARAMETERS_FILE:-$HERE/main.parameters.json}"

command -v az >/dev/null 2>&1 || { echo "Azure CLI (az) is required."; exit 1; }
[[ -f "$PARAMS" ]] || { echo "Missing $PARAMS. Copy main.parameters.example.json, fill it in, and never commit it."; exit 1; }
if grep -q '<set-me' "$PARAMS"; then
  echo "$PARAMS still contains <set-me...> placeholders. Fill them in first."
  exit 1
fi
az account show >/dev/null 2>&1 || { echo "Not logged in. Run 'az login' first."; exit 1; }

echo "Compiling Bicep..."
az bicep build --file "$HERE/main.bicep" --stdout >/dev/null

echo "Ensuring resource group $AZURE_RESOURCE_GROUP in $AZURE_LOCATION..."
az group create --name "$AZURE_RESOURCE_GROUP" --location "$AZURE_LOCATION" --only-show-errors >/dev/null

case "$MODE" in
  validate)
    echo "Validating (no resources created)..."
    az deployment group validate \
      --resource-group "$AZURE_RESOURCE_GROUP" \
      --template-file "$HERE/main.bicep" \
      --parameters "@$PARAMS" --only-show-errors
    ;;
  deploy)
    echo "Deploying..."
    az deployment group create \
      --name "ch99-human_in_loop_expert_knowledge-$(date -u +%Y%m%d%H%M%S)" \
      --resource-group "$AZURE_RESOURCE_GROUP" \
      --template-file "$HERE/main.bicep" \
      --parameters "@$PARAMS" --only-show-errors
    ;;
  *)
    echo "Unknown AZURE_DEPLOYMENT_MODE=$MODE (use validate or deploy)."
    exit 1
    ;;
esac
