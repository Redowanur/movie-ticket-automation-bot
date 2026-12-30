import { NextRequest, NextResponse } from "next/server";
import { isUuid, listVenues, showDates } from "@/lib/kichole";

export async function GET(req: NextRequest) {
  const movieId = req.nextUrl.searchParams.get("movieId");
  if (!isUuid(movieId)) return NextResponse.json({ error: "invalid movieId" }, { status: 400 });
  try {
    const [dates, venues] = await Promise.all([showDates(movieId), listVenues()]);
    return NextResponse.json({ dates, venues });
  } catch (e) {
    return NextResponse.json({ error: (e as Error).message }, { status: 502 });
  }
}
