// Owner-approved private GHCR: no Azure registry, identity or RBAC resources.
targetScope = 'resourceGroup'
resource env 'Microsoft.App/managedEnvironments@2026-01-01' = {
  name: 'rgai-dev-p0249-cpu-env'
  location: 'centralindia'
  tags: {
    app: 'RetailGrowthAI'
    environment: 'dev'
    purpose: 'p0249-cpu-render'
  }
  properties: {
    appLogsConfiguration: { destination: 'none' }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
  }
}
