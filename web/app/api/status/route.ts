import { NextResponse } from "next/server";
import { readStatus, readTarget } from "@/lib/state";

export async function GET() {
  const [status, target] = await Promise.all([readStatus(), readTarget()]);
  return NextResponse.json({ status, target });
}
