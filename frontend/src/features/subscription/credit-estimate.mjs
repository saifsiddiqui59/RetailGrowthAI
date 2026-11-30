export function creditEstimate(rates, operation, quantity) {
  if (!rates || !Object.hasOwn(rates, operation) || !Number.isSafeInteger(rates[operation]) ||
      rates[operation] < 1 || rates[operation] > 100000 || !Number.isSafeInteger(quantity) ||
      quantity < 1 || quantity > 1000) throw new Error('Invalid credit estimate')
  if (operation !== 'premium_motion_second' && quantity !== 1) throw new Error('Only motion is priced by duration')
  return rates[operation] * quantity
}
