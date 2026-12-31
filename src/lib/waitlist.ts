import fs from "fs";

/**
 * The waitlist: people without a code who left an email to hear when Transmute opens (data/waitlist.jsonl, one
 * {email, at} a line). Personal data: never log an address, send it anywhere, or answer in a way that says who is on
 * the list. `python3 pipeline/waitlist.py count` says how many there are; nothing sends email yet.
 */
export const MAX_EMAIL = 254;
export const MAX_ROWS = 5000;

/** The address as it's stored, or null if it isn't one. Shape only: a real check would be a confirmation email. */
export function cleanEmail(value: unknown): string | null {
  if (typeof value !== "string" || value.length > 2 * MAX_EMAIL) return null;
  const email = value.trim().toLowerCase();
  return email.length <= MAX_EMAIL && /^[^\s@"<>(),;:\\]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/.test(email) ? email : null;
}

/** Save an address. True for a new one and for one already there, so the answer can't tell them apart: a full list or a
 * file that can't be written fails for both. */
export function join(file: string, email: string, now = new Date()): boolean {
  try {
    const text = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
    const known = new Set<unknown>();
    for (const line of text.split("\n")) {
      try {
        if (line.trim()) known.add((JSON.parse(line) as { email?: unknown }).email);
      } catch {} // a line cut off by a crash
    }
    if (known.size >= MAX_ROWS) return false;
    const row = `${text && !text.endsWith("\n") ? "\n" : ""}${JSON.stringify({ email, at: now.toISOString() })}\n`;
    fs.appendFileSync(file, known.has(email) ? "" : row, { mode: 0o600 });
    return true;
  } catch {
    return false;
  }
}
