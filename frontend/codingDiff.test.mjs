import assert from 'node:assert/strict'
import test from 'node:test'
import { diffLines } from './src/codingDiff.ts'

test('diff viewer marks changed lines and preserves context',()=>{
  assert.deepEqual(diffLines('one\nold\nthree','one\nnew\nthree'),[
    {kind:'same',text:'one'},{kind:'removed',text:'old'},{kind:'added',text:'new'},{kind:'same',text:'three'},
  ])
})

test('large diff uses bounded replacement rows',()=>{
  const before=Array.from({length:1200},(_,i)=>`old-${i}`).join('\n')
  const after=Array.from({length:1200},(_,i)=>`new-${i}`).join('\n')
  const rows=diffLines(before,after)
  assert.deepEqual(rows,[{kind:'removed',text:before},{kind:'added',text:after}])
})
