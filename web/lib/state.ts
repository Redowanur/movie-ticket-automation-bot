import { promises as fs } from "fs";
import path from "path";

const STATE_DIR = process.env.STATE_DIR ?? path.resolve(process.cwd(), "../state");
const TARGET = path.join(STATE_DIR, "target.json");
const STATUS = path.join(STATE_DIR, "status.json");

export type Target = {
  movieId: string;
  slug: string;
  title: string;
  targetDate: string;
  ticketCount: number;
  autoLock: boolean;
  branchSlugs: string[];
  enabled: boolean;
  armedAt: string;
};

async function readJson<T>(file: string): Promise<T | null> {
  try {
    return JSON.parse(await fs.readFile(file, "utf8")) as T;
  } catch {
    return null;
  }
}

export const readTarget = () => readJson<Target>(TARGET);
export const readStatus = () => readJson<Record<string, unknown>>(STATUS);

export async function writeTarget(target: Target): Promise<void> {
  const tmp = `${TARGET}.${process.pid}.tmp`;
  await fs.writeFile(tmp, JSON.stringify(target, null, 2));
  await fs.rename(tmp, TARGET); // atomic: the bot never sees a half-written file
}

export async function clearTarget(): Promise<void> {
  await fs.rm(TARGET, { force: true });
}
