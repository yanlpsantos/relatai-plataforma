import { Extension, Node, mergeAttributes } from '@tiptap/core'
import { EditorContent, useEditor, useEditorState } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import { AlignCenter, AlignJustify, AlignLeft, AlignRight, Bold, Braces, Italic, Underline } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { cn } from '@/lib/utils'

import type { Align, Inline, TextBlock } from './definition'
import { type ValueGroup, type ValueInline, cleanContent, fromDoc, toDoc } from './text'

/** Valor dentro do texto (data de emissão, resposta, total, campo): uma etiqueta que não se edita letra a letra. */
const ValueNode = Node.create({
  name: 'value',
  group: 'inline',
  inline: true,
  atom: true,
  selectable: true,
  addAttributes() {
    return {
      value: { default: '', rendered: false, parseHTML: (element) => element.getAttribute('data-value') ?? '' },
      label: { default: '', rendered: false, parseHTML: (element) => element.textContent ?? '' },
    }
  },
  parseHTML() {
    return [{ tag: 'span[data-value]' }]
  },
  renderHTML({ node, HTMLAttributes }) {
    return [
      'span',
      mergeAttributes(HTMLAttributes, {
        'data-value': node.attrs.value,
        class: 'mx-0.5 rounded bg-brand-50 px-1 py-px text-[0.9em] text-brand-800 ring-brand-300 [&.ProseMirror-selectednode]:ring-2',
      }),
      node.attrs.label,
    ]
  },
})

const LEVELS: { value: string; label: string }[] = [
  { value: 'h1', label: 'Título grande' },
  { value: 'h2', label: 'Título' },
  { value: 'h3', label: 'Subtítulo' },
  { value: 'p', label: 'Texto' },
]

const ALIGNS: { value: Align; label: string; icon: typeof AlignLeft }[] = [
  { value: 'left', label: 'Alinhar à esquerda', icon: AlignLeft },
  { value: 'center', label: 'Centralizar', icon: AlignCenter },
  { value: 'right', label: 'Alinhar à direita', icon: AlignRight },
  { value: 'justify', label: 'Justificar', icon: AlignJustify },
]

function ToolButton({ label, active, onClick, children }: { label: string; active?: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={active}
      title={label}
      // Não tira o foco do texto (a seleção continua onde estava).
      onMouseDown={(event) => event.preventDefault()}
      onClick={onClick}
      className={cn(
        'flex size-7 items-center justify-center rounded text-slate-600 outline-none hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-brand-500',
        active && 'bg-brand-50 text-brand-800',
      )}
    >
      {children}
    </button>
  )
}

function ValueMenu({ groups, onInsert }: { groups: ValueGroup[]; onInsert: (item: ValueGroup['items'][number]) => void }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="relative">
      <button
        type="button"
        aria-expanded={open}
        onMouseDown={(event) => event.preventDefault()}
        onClick={() => setOpen(!open)}
        className="flex h-7 items-center gap-1 rounded px-2 text-xs font-medium text-brand-800 outline-none hover:bg-brand-50 focus-visible:ring-2 focus-visible:ring-brand-500"
      >
        <Braces aria-hidden className="size-3.5" /> Inserir valor
      </button>
      {open && (
        <div role="menu" aria-label="Valores" className="absolute top-8 left-0 z-30 max-h-72 w-64 overflow-y-auto rounded-md border border-slate-200 bg-white py-1 shadow-lg">
          {groups.map((group) => (
            <div key={group.label} role="group" aria-label={group.label}>
              <p className="px-3 pt-2 pb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">{group.label}</p>
              {group.items.map((item) => (
                <button
                  key={JSON.stringify(item.inline)}
                  type="button"
                  role="menuitem"
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => {
                    onInsert(item)
                    setOpen(false)
                  }}
                  className="block w-full px-3 py-1.5 text-left text-sm hover:bg-brand-50"
                >
                  {item.label}
                </button>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * Um título ou texto em edição (um de cada vez na folha). Enter cria um texto novo embaixo;
 * Shift+Enter quebra a linha. Desfazer dentro do texto é do próprio texto; fora dele, do editor.
 */
export function TextEditor({
  block,
  groups,
  label,
  onChange,
  onEnter,
}: {
  block: TextBlock
  groups: ValueGroup[]
  label: (inline: ValueInline) => string
  onChange: (block: TextBlock, group: string) => void
  onEnter: () => void
}) {
  const latest = useRef({ block, onChange, onEnter })
  useEffect(() => {
    latest.current = { block, onChange, onEnter }
  })
  const editor = useEditor({
    extensions: [
      StarterKit.configure({
        heading: false,
        bulletList: false,
        orderedList: false,
        listItem: false,
        listKeymap: false,
        blockquote: false,
        code: false,
        codeBlock: false,
        horizontalRule: false,
        strike: false,
        link: false,
      }),
      ValueNode,
      Extension.create({
        name: 'enterCreatesBlock',
        addKeyboardShortcuts() {
          return {
            Enter: () => {
              latest.current.onEnter()
              return true
            },
          }
        },
      }),
    ],
    content: toDoc(block.content, label),
    autofocus: 'end',
    editorProps: {
      attributes: {
        'aria-label': block.type === 'heading' ? 'Título' : 'Texto',
        'aria-multiline': 'true',
        class: 'min-h-[1lh] whitespace-pre-wrap outline-none',
      },
    },
    onUpdate: ({ editor: current }) => {
      const { block: currentBlock, onChange: change } = latest.current
      change({ ...currentBlock, content: cleanContent(fromDoc(current.getJSON())) }, 'text')
    },
  })

  // Desfazer/refazer do editor (fora do texto) muda o bloco por fora: o texto acompanha.
  useEffect(() => {
    // Escondido e mostrado de novo (Suspense), o React reusa a instância antiga já destruída.
    if (!editor || editor.isDestroyed) return
    const shown = JSON.stringify(cleanContent(fromDoc(editor.getJSON())))
    if (shown !== JSON.stringify(block.content)) editor.commands.setContent(toDoc(block.content, label), { emitUpdate: false })
  }, [editor, block.content, label])

  const marks = useEditorState({
    editor,
    selector: ({ editor: current }) => ({
      bold: current?.isActive('bold') ?? false,
      italic: current?.isActive('italic') ?? false,
      underline: current?.isActive('underline') ?? false,
    }),
  })

  const level = block.type === 'heading' ? `h${block.level ?? 1}` : 'p'
  const setLevel = (value: string) => {
    const content: Inline[] = block.content
    const align = block.align
    onChange(
      value === 'p'
        ? { type: 'paragraph', content, ...(align ? { align } : {}) }
        : { type: 'heading', level: Number(value.slice(1)) as 1 | 2 | 3, content, ...(align ? { align } : {}) },
      'level',
    )
  }

  return (
    <div className="flex flex-col gap-1">
      <div role="toolbar" aria-label="Formatação do texto" className="flex flex-wrap items-center gap-0.5 rounded-md border border-slate-200 bg-white px-1 py-0.5 text-sm font-normal shadow-sm">
        <select
          aria-label="Tipo de texto"
          value={level}
          onChange={(e) => setLevel(e.target.value)}
          className="h-7 rounded border-0 bg-transparent px-1 text-xs text-slate-700 hover:bg-slate-100"
        >
          {LEVELS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <span aria-hidden className="mx-1 h-5 w-px bg-slate-200" />
        <ToolButton label="Negrito" active={marks?.bold} onClick={() => editor?.chain().focus().toggleBold().run()}>
          <Bold aria-hidden className="size-3.5" />
        </ToolButton>
        <ToolButton label="Itálico" active={marks?.italic} onClick={() => editor?.chain().focus().toggleItalic().run()}>
          <Italic aria-hidden className="size-3.5" />
        </ToolButton>
        <ToolButton label="Sublinhado" active={marks?.underline} onClick={() => editor?.chain().focus().toggleUnderline().run()}>
          <Underline aria-hidden className="size-3.5" />
        </ToolButton>
        <span aria-hidden className="mx-1 h-5 w-px bg-slate-200" />
        {ALIGNS.map(({ value, label: alignLabel, icon: Icon }) => (
          <ToolButton key={value} label={alignLabel} active={(block.align ?? 'left') === value} onClick={() => onChange({ ...block, align: value }, 'align')}>
            <Icon aria-hidden className="size-3.5" />
          </ToolButton>
        ))}
        {groups.length > 0 && (
          <>
            <span aria-hidden className="mx-1 h-5 w-px bg-slate-200" />
            <ValueMenu
              groups={groups}
              onInsert={(item) =>
                editor?.chain().focus().insertContent({ type: 'value', attrs: { value: JSON.stringify(item.inline), label: item.label } }).run()
              }
            />
          </>
        )}
      </div>
      <EditorContent editor={editor} />
    </div>
  )
}
