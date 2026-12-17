type DiffKind = "added" | "removed" | "header" | "plain";

export function diffChunks(diff: string): {kind: DiffKind; text: string}[] {
  const chunks: {kind: DiffKind; text: string}[] = [];
  let inHunk = false;
  for (const line of diff.match(/[^\n]*\n|[^\n]+$/g) ?? []) {
    let kind: DiffKind = "plain";
    if (line.startsWith("diff --git ")) {
      inHunk = false;
      kind = "header";
    } else if (line.startsWith("@@ ")) {
      inHunk = true;
      kind = "header";
    } else if (!inHunk && (line.startsWith("+++ ") || line.startsWith("--- "))) {
      kind = "header";
    } else if (inHunk && line.startsWith("+")) {
      kind = "added";
    } else if (inHunk && line.startsWith("-")) {
      kind = "removed";
    }

    const previous = chunks.at(-1);
    if (previous?.kind === kind) previous.text += line;
    else chunks.push({kind, text: line});
  }
  return chunks;
}
