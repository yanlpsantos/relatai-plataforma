import { type Definition, mainDataset } from './definition'
import { isAdvanced } from './filters'

/** Partes do relatório que existem mas ainda não aparecem no editor (continuam valendo). */
export function hiddenFeatures(definition: Definition): string[] {
  const dataset = mainDataset(definition)
  const features: string[] = []
  if (dataset.filter && isAdvanced(definition)) features.push('um filtro avançado')
  if (definition.data.datasets.length > 1) features.push('outros conjuntos de dados')
  return features
}
