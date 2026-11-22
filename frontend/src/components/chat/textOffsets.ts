// 後端位置按 Unicode 碼點計算，字串切片使用 UTF-16 索引。
export function codePointOffsets(text: string) {
  let offset = 0
  const offsets = [offset]
  for (const character of text) {
    offset += character.length
    offsets.push(offset)
  }
  return offsets
}
