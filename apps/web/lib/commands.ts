/** Command palette ranking: pure, so it is unit-tested without a browser. */
export interface Command { id: string; label: string; group: string; keywords?: string; hint?: string; }

function score(command: Command, words: string[]): number {
  const label = command.label.toLowerCase();
  const text = `${label} ${command.group.toLowerCase()} ${(command.keywords ?? "").toLowerCase()}`;
  let total = 0;
  for (const word of words) {
    if (label.startsWith(word)) total += 6;
    else if (label.split(/\s+/u).some(part => part.startsWith(word))) total += 4;
    else if (text.includes(word)) total += 2;
    else return 0;
  }
  return total;
}

/** Commands matching every typed word, best first; with no query, the list as given. */
export function rankCommands<T extends Command>(query: string, commands: T[]): T[] {
  const words = query.trim().toLowerCase().split(/\s+/u).filter(Boolean);
  if (!words.length) return commands;
  return commands
    .map((command, index) => ({ command, index, value: score(command, words) }))
    .filter(item => item.value > 0)
    .sort((a, b) => b.value - a.value || a.index - b.index)
    .map(item => item.command);
}

/** Two-key "go to" shortcuts (press g, then the letter). */
export const GO_KEYS: Record<string, string> = {
  d: "/dashboard", a: "/approvals", c: "/copilot", g: "/agents", i: "/inventory", n: "/invoices", p: "/purchases", s: "/appointments",
};

/** True when a key press belongs to a text field, so shortcuts must not fire. */
export function isTypingTarget(tag: string | undefined, editable: boolean): boolean {
  return editable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}
