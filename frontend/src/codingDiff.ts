export type DiffRow = {kind:'same'|'added'|'removed';text:string}
const MAX_CELLS=1000000

export function diffLines(before:string,after:string):DiffRow[] {
  if(before===after)return before.split('\n').map(text=>({kind:'same',text}))
  const left=before.split('\n'),right=after.split('\n'),n=left.length,m=right.length
  if((n+1)*(m+1)>MAX_CELLS)return [{kind:'removed',text:before},{kind:'added',text:after}]
  const width=m+1,table=new Uint32Array((n+1)*width)
  for(let i=n-1;i>=0;i--)for(let j=m-1;j>=0;j--)table[i*width+j]=left[i]===right[j]?table[(i+1)*width+j+1]+1:Math.max(table[(i+1)*width+j],table[i*width+j+1])
  const rows:DiffRow[]=[];let i=0,j=0
  while(i<n||j<m){
    if(i<n&&j<m&&left[i]===right[j]){rows.push({kind:'same',text:left[i]});i++;j++}
    else if(i<n&&(j===m||table[(i+1)*width+j]>=table[i*width+j+1])){rows.push({kind:'removed',text:left[i++]})}
    else rows.push({kind:'added',text:right[j++]})
  }
  return rows
}
