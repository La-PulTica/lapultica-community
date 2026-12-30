export interface MonogramStyle {
  initials: string;
  bg: string;
  fg: string;
}

const PALETTES: Array<{ bg: string; fg: string }> = [
  { bg: "#D1FAE5", fg: "#065F46" }, // esmeralda suave
  { bg: "#FEF3C7", fg: "#92400E" }, // ámbar cálido
  { bg: "#DBEAFE", fg: "#1E40AF" }, // azul limpio
  { bg: "#FCE7F3", fg: "#9D174D" }, // rosa suave
  { bg: "#E0E7FF", fg: "#3730A3" }, // índigo suave
  { bg: "#FFEDD5", fg: "#9A3412" }, // terracota
  { bg: "#E7E5E4", fg: "#292524" }, // piedra cálida
  { bg: "#CCFBF1", fg: "#115E59" }, // verde agua
];

function hashText(text: string): number {
  let hash = 0;
  for (let i = 0; i < text.length; i += 1) {
    hash = (hash * 31 + text.charCodeAt(i)) | 0;
  }
  return Math.abs(hash);
}

export function getInitials(label: string): string {
  const cleaned = label.trim().replace(/\s+/g, " ");
  if (!cleaned) return "LP";
  const words = cleaned.split(" ");
  if (words.length >= 2) {
    return `${words[0][0] ?? ""}${words[1][0] ?? ""}`.toUpperCase();
  }
  return cleaned.slice(0, 2).toUpperCase();
}

export function getMonogramStyle(label: string): MonogramStyle {
  const palette = PALETTES[hashText(label) % PALETTES.length];
  return {
    initials: getInitials(label),
    bg: palette.bg,
    fg: palette.fg,
  };
}
