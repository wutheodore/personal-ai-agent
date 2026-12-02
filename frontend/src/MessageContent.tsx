import { useRef, useState } from 'react'
import type { ReactNode } from 'react'

import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

function CodeBlock({
  children,
}: {
  children: ReactNode
}) {
  const codeRef = useRef<HTMLPreElement>(null)

  const [copyStatus, setCopyStatus] =
    useState('Copy code')

  const copyCode = async () => {
    const code = codeRef.current?.textContent

    if (!code) return

    try {
      await navigator.clipboard.writeText(code)

      setCopyStatus('Copied!')
    } catch {
      setCopyStatus('Copy failed')
    }
  }

  return (
    <div className="code-block">
      <div className="code-toolbar">
        <span>Code</span>

        <button
          type="button"
          className="copy-button"
          onClick={() => void copyCode()}
        >
          {copyStatus}
        </button>
      </div>

      <pre ref={codeRef}>{children}</pre>
    </div>
  )
}

export default function MessageContent({
  content,
  markdown = false,
}: {
  content: string
  markdown?: boolean
}) {
  if (!markdown) {
    return (
      <div className="plain-content">
        {content}
      </div>
    )
  }

  return (
    <div className="markdown-body">
      <Markdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        components={{
          pre: ({ children }) => (
            <CodeBlock>
              {children}
            </CodeBlock>
          ),

          table: ({ children }) => (
            <div className="table-scroll">
              <table>{children}</table>
            </div>
          ),

          a: ({ children }) => (
            <span className="safe-link">
              {children}
            </span>
          ),

          img: ({ alt }) => (
            <span className="blocked-image">
              [Image omitted: {alt || 'image'}]
            </span>
          ),
        }}
      >
        {content}
      </Markdown>
    </div>
  )
}