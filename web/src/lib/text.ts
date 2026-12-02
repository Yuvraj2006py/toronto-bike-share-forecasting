/** "1 station", "3 stations". */
export function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}
