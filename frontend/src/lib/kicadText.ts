/**
 * KiCad text markup helpers.
 *
 * KiCad uses `~{TEXT}` for an inverted/overbar signal name (e.g. active-low
 * chip select `~{CS}`), and `~~` for a literal tilde.
 */
export interface KicadTextSegment {
  text: string;
  overbar: boolean;
}

export function parseKicadText(input: string): KicadTextSegment[] {
  const source = input ?? '';
  const out: KicadTextSegment[] = [];
  let buf = '';
  const flush = () => {
    if (buf) {
      out.push({ text: buf, overbar: false });
      buf = '';
    }
  };
  let i = 0;
  while (i < source.length) {
    if (source[i] === '~' && source[i + 1] === '{') {
      let depth = 1;
      let j = i + 2;
      while (j < source.length && depth > 0) {
        if (source[j] === '~' && source[j + 1] === '{') {
          depth++;
          j += 2;
          continue;
        }
        if (source[j] === '}') {
          depth--;
          if (depth === 0) break;
        }
        j++;
      }
      if (depth === 0) {
        flush();
        const inner = parseKicadText(source.slice(i + 2, j));
        for (const seg of inner) {
          out.push({ text: seg.text, overbar: !seg.overbar });
        }
        i = j + 1;
        continue;
      }
    } else if (source[i] === '~' && source[i + 1] === '~') {
      buf += '~';
      i += 2;
      continue;
    }
    buf += source[i];
    i++;
  }
  flush();
  if (!out.length) out.push({ text: '', overbar: false });
  return out;
}

export function hasKicadMarkup(text: string): boolean {
  return !!text && (text.includes('~{') || text.includes('~~'));
}

export function plainKicadText(input: string): string {
  return parseKicadText(input)
    .map((seg) => seg.text)
    .join('');
}
