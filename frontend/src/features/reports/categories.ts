import type { TagTint } from '@/components/ui/tag'

import type { CategoriesOverview, CategoryRef, Subcategory } from './types'

/** “Colaborador › Documentos” (ou só o nome, numa categoria). */
export const categoryPath = (category: CategoryRef) =>
  category.parent ? `${category.parent.name} › ${category.name}` : category.name

/** Uma categoria ou subcategoria pelo id, com a categoria-mãe (numa subcategoria). */
export function findCategory(
  overview: CategoriesOverview | undefined,
  id: string | null,
): { category: Subcategory; parent: Subcategory | null } | null {
  if (!overview || !id) return null
  for (const category of overview.categories) {
    if (category.id === id) return { category, parent: null }
    const sub = category.subcategories.find((s) => s.id === id)
    if (sub) return { category: sub, parent: category }
  }
  return null
}

/**
 * Para as listas de escolha: cada categoria seguida das subcategorias dela. Categoria com
 * subcategorias não recebe relatório (`disabled`): só as subcategorias dela.
 */
export function categoryOptions(
  overview: CategoriesOverview | undefined,
): { id: string; label: string; disabled: boolean }[] {
  return (overview?.categories ?? []).flatMap((category) => [
    { id: category.id, label: category.name, disabled: category.subcategories.length > 0 },
    ...category.subcategories.map((sub) => ({ id: sub.id, label: `${category.name} › ${sub.name}`, disabled: false })),
  ])
}

/** O relatório está direto numa categoria que tem subcategorias (precisa ir para uma delas). */
export function needsSubfolder(overview: CategoriesOverview | undefined, category: CategoryRef | null): boolean {
  if (!category || category.parent) return false
  return (overview?.categories.find((c) => c.id === category.id)?.subcategories.length ?? 0) > 0
}

const TINTS: TagTint[] = ['blue', 'green', 'yellow', 'red']

/** Cor pastel da etiqueta de uma pasta: a mesma para a categoria e as subcategorias dela. */
export function categoryTint(overview: CategoriesOverview | undefined, category: CategoryRef | null): TagTint {
  if (!category) return 'gray'
  const top = category.parent?.id ?? category.id
  const index = overview?.categories.findIndex((c) => c.id === top) ?? -1
  return index < 0 ? 'gray' : (TINTS[index % TINTS.length] ?? 'gray')
}
