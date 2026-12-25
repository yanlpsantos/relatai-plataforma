import { useCallback, useReducer } from 'react'

/** Desfazer/refazer local: até `LIMIT` passos, enquanto a tela estiver aberta. */
export const LIMIT = 100

interface State<T> {
  past: T[]
  present: T
  future: T[]
  /** Edições seguidas com a mesma chave (digitar um título) viram um passo só. */
  group: string | null
}

type Action<T> =
  | { type: 'set'; value: T; group?: string }
  | { type: 'undo' }
  | { type: 'redo' }
  | { type: 'reset'; value: T }

function reducer<T>(state: State<T>, action: Action<T>): State<T> {
  switch (action.type) {
    case 'set': {
      if (action.value === state.present) return state
      if (action.group && action.group === state.group) {
        return { ...state, present: action.value, future: [] }
      }
      return {
        past: [...state.past, state.present].slice(-LIMIT),
        present: action.value,
        future: [],
        group: action.group ?? null,
      }
    }
    case 'undo': {
      const previous = state.past.at(-1)
      if (previous === undefined) return state
      return { past: state.past.slice(0, -1), present: previous, future: [state.present, ...state.future], group: null }
    }
    case 'redo': {
      const [next, ...future] = state.future
      if (next === undefined) return state
      return { past: [...state.past, state.present], present: next, future, group: null }
    }
    case 'reset':
      return { past: [], present: action.value, future: [], group: null }
  }
}

export function useHistory<T>(initial: T) {
  const [state, dispatch] = useReducer(reducer<T>, { past: [], present: initial, future: [], group: null })
  return {
    value: state.present,
    canUndo: state.past.length > 0,
    canRedo: state.future.length > 0,
    set: useCallback((value: T, group?: string) => dispatch({ type: 'set', value, group }), []),
    undo: useCallback(() => dispatch({ type: 'undo' }), []),
    redo: useCallback(() => dispatch({ type: 'redo' }), []),
    reset: useCallback((value: T) => dispatch({ type: 'reset', value }), []),
  }
}
