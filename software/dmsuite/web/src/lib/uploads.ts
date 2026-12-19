// What the browser checks before it sends a file (T6.37). The server checks the same and has the last word.
export const IMAGE_MB = 20;
export const MAP_FILE_MB = 60;
const IMAGE = /\.(png|jpe?g|webp)$/i;
const UVTT = /\.(dd2vtt|uvtt)$/i;

/** Why a file can't be sent as a map, or "" when it can. */
export function mapProblem(f: File): string {
  if (UVTT.test(f.name)) return f.size > MAP_FILE_MB * 1024 * 1024 ? `map files are limited to ${MAP_FILE_MB} MB` : "";
  if (!IMAGE.test(f.name)) return "choose a PNG, JPEG, WebP, .dd2vtt or .uvtt file";
  return f.size > IMAGE_MB * 1024 * 1024 ? `images are limited to ${IMAGE_MB} MB` : "";
}

/** Why a file can't be a token's art, or "". */
export function artProblem(f: File): string {
  if (!IMAGE.test(f.name)) return "choose a PNG, JPEG or WebP picture";
  return f.size > IMAGE_MB * 1024 * 1024 ? `images are limited to ${IMAGE_MB} MB` : "";
}

export const isPicture = (f: File) => IMAGE.test(f.name);
