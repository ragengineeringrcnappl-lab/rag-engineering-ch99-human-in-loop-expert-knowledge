// Chapter 99 - Human-in-the-Loop Expert Knowledge: Azure template (Container Apps, PostgreSQL flexible server, Azure OpenAI).
// STATUS: compiled with the Bicep CLI (`bicep build`); NOT deployed to Azure in this build. The Azure CLI was not
// available, so no `az deployment` what-if or validate has run. Treat it as a template to review, not a tested deployment.
// All data is synthetic.

@description('Deployment location')
param location string = resourceGroup().location

@description('Short name prefix for resources (lowercase, 3-10 chars)')
@minLength(3)
@maxLength(10)
param prefix string = 'hil'

@description('Container images, pushed to Azure Container Registry by your pipeline')
param controlImage string
param dataImage string
param uiImage string

@secure()
@description('PostgreSQL administrator password')
param dbAdminPassword string

@secure()
@description('Identity signing secret (32+ chars). Store in Key Vault in production.')
param identitySecret string

@secure()
@description('Service-to-service secret (32+ chars).')
param serviceSecret string

var uniq = uniqueString(resourceGroup().id)
var dbName = '${prefix}-pg-${uniq}'
var aoaiName = '${prefix}-aoai-${uniq}'
var kvName = take('${prefix}kv${uniq}', 24)
var envName = '${prefix}-env-${uniq}'

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${prefix}-logs-${uniq}'
  location: location
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: 30 }
}

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: kvName
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
  }
}

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2023-12-01-preview' = {
  name: dbName
  location: location
  sku: { name: 'Standard_B2s', tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: 'hiladmin'
    administratorLoginPassword: dbAdminPassword
    storage: { storageSizeGB: 32 }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
  }
}

resource pgDatabase 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2023-12-01-preview' = {
  parent: pg
  name: 'medinfo'
}

resource pgExtensions 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2023-12-01-preview' = {
  parent: pg
  name: 'azure.extensions'
  properties: { value: 'VECTOR', source: 'user-override' }
}

resource aoai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: aoaiName
  location: location
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: { customSubDomainName: aoaiName, publicNetworkAccess: 'Enabled' }
}

resource embeddingDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: 'text-embedding-3-large'
  sku: { name: 'Standard', capacity: 120 }
  properties: { model: { format: 'OpenAI', name: 'text-embedding-3-large', version: '1' } }
}

resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: 'gpt-4o-mini'
  sku: { name: 'Standard', capacity: 30 }
  properties: { model: { format: 'OpenAI', name: 'gpt-4o-mini', version: '2024-07-18' } }
  dependsOn: [ embeddingDeployment ]
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: envName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: logs.properties.customerId, sharedKey: logs.listKeys().primarySharedKey }
    }
  }
}

var sharedEnv = [
  { name: 'ENVIRONMENT', value: 'production' }
  { name: 'DATABASE_URL', value: 'postgresql://hiladmin:${dbAdminPassword}@${pg.properties.fullyQualifiedDomainName}:5432/medinfo?sslmode=require' }
  { name: 'IDENTITY_SECRET', value: identitySecret }
  { name: 'SERVICE_SECRET', value: serviceSecret }
  { name: 'DEMO_IDENTITY_ENABLED', value: 'false' }
  { name: 'EMBEDDING_MODEL_ID', value: 'text-embedding-3-large' }
  { name: 'EMBEDDING_DIMENSIONS', value: '1536' }
  { name: 'FF_AZURE_EMBEDDINGS_ENABLED', value: 'true' }
  { name: 'FF_AZURE_CHAT_ENABLED', value: 'true' }
  { name: 'FF_DUPLICATE_DETECTION_ENABLED', value: 'true' }
  { name: 'FF_EVAL_GATE_ENABLED', value: 'true' }
  { name: 'AZURE_OPENAI_ENDPOINT', value: aoai.properties.endpoint }
  { name: 'AZURE_OPENAI_API_KEY', value: aoai.listKeys().key1 }
  { name: 'AZURE_EMBEDDING_DEPLOYMENT', value: 'text-embedding-3-large' }
  { name: 'AZURE_CHAT_DEPLOYMENT', value: 'gpt-4o-mini' }
]

resource control 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-control'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: { ingress: { external: false, targetPort: 8001 } }
    template: {
      containers: [
        { name: 'control', image: controlImage, command: [ 'uvicorn', 'app.control_plane.api:app', '--host', '0.0.0.0', '--port', '8001' ], env: sharedEnv }
      ]
      scale: { minReplicas: 2, maxReplicas: 4 }
    }
  }
}

resource data 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-data'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: { ingress: { external: false, targetPort: 8000 } }
    template: {
      containers: [
        { name: 'data', image: dataImage, command: [ 'uvicorn', 'app.data_plane.api:app', '--host', '0.0.0.0', '--port', '8000' ], env: concat(sharedEnv, [ { name: 'CONTROL_PLANE_URL', value: 'https://${control.properties.configuration.ingress.fqdn}' } ]) }
      ]
      scale: { minReplicas: 2, maxReplicas: 6 }
    }
  }
}

resource ui 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-ui'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: { ingress: { external: true, targetPort: 80 } }
    template: {
      containers: [ { name: 'ui', image: uiImage } ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
}

output uiUrl string = 'https://${ui.properties.configuration.ingress.fqdn}'
