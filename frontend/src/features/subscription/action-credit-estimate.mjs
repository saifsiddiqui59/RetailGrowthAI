export function validateActionCreditEstimate(value, shopId, operation) {
  if (!value || value.shop_id !== shopId || value.operation !== operation ||
      typeof value.enabled !== 'boolean' || typeof value.active !== 'boolean' ||
      (value.enabled ? !Number.isSafeInteger(value.credits) || value.credits < 1 || value.credits > 100000 : value.credits !== null)) {
    throw new Error('Invalid credit estimate')
  }
  return value
}
