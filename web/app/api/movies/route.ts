import { NextResponse } from "next/server";
import { listMovies } from "@/lib/kichole";

export async function GET() {
  try {
    return NextResponse.json(await listMovies());
  } catch (e) {
    return NextResponse.json({ error: (e as Error).message }, { status: 502 });
  }
}
