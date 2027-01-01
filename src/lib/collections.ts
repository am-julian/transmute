import fs from "fs";
import { OWNER, OWNER_ID, OWNER_NAME, type Viewer, viewerFrom } from "@/lib/access";
import { dataPath } from "@/lib/pipeline";

/**
 * Whose collection the site uses: the owner's ManaBox export, or a friend's list in data/collections/<id>.csv.
 * Chosen in the header and kept in a cookie; every pipeline run gets it as TRANSMUTE_COLLECTION, so each collection
 * has its own cards, decks folder and Collection page. A friend's collection is theirs: only the owner and the rater
 * with the same id (R1 signs in as rater "r1") see it or can switch to it; everyone else gets the owner's.
 */
export const COLLECTION_COOKIE = "tm_collection";
export const DEFAULT_COLLECTION = OWNER_ID;
/** The public demo's sample collection (data/collections/demo.csv, written by pipeline/demo_collection.py). A guest
 * is pinned to it, whatever cookie they send, and never sees the owner's or a friend's. */
export const DEMO_COLLECTION = "demo";
const ID = /^[a-z0-9_-]{1,32}$/;

export type CollectionInfo = { id: string; label: string };

function label(id: string) {
  return id.length <= 4 ? id.toUpperCase() : id[0].toUpperCase() + id.slice(1);
}

/** May this viewer use this collection? The owner's: anyone signed in. A friend's: the owner and that friend. */
export function maySee(id: string, viewer: Viewer): boolean {
  if (viewer.kind === "guest") return id === DEMO_COLLECTION;
  if (viewer.kind !== "owner" && viewer.kind !== "rater") return false;
  if (id === DEMO_COLLECTION) return viewer.kind === "owner";
  return id === DEFAULT_COLLECTION || viewer.kind === "owner" || (viewer.kind === "rater" && viewer.id === id);
}

/** The collections this viewer may switch between (every one on disk, for the owner). */
export function listCollections(viewer: Viewer): CollectionInfo[] {
  if (viewer.kind === "guest") return [{ id: DEMO_COLLECTION, label: "Sample" }];
  const dir = dataPath("collections");
  const ids = fs.existsSync(dir)
    ? fs
        .readdirSync(dir)
        .filter((f) => f.endsWith(".csv") && ID.test(f.slice(0, -4)))
        .map((f) => f.slice(0, -4))
        .sort()
    : [];
  const all = [{ id: DEFAULT_COLLECTION, label: OWNER_NAME || "My collection" }, ...ids.filter((id) => id !== DEFAULT_COLLECTION).map((id) => ({ id, label: label(id) }))];
  return all.filter((c) => maySee(c.id, viewer));
}

export function collectionFrom(request: Request): string {
  const raw = (request.headers.get("cookie") ?? "")
    .split(";")
    .map((c) => c.trim())
    .find((c) => c.startsWith(`${COLLECTION_COOKIE}=`))
    ?.slice(COLLECTION_COOKIE.length + 1);
  return collectionFromCookie(raw, viewerFrom(request));
}

/** The collection a cookie value switches on for this viewer. Checked on every request, so an old cookie (or a
 * hand-made one) can't open someone else's collection. */
export function collectionFromCookie(raw: string | undefined, viewer: Viewer): string {
  if (viewer.kind === "guest") return DEMO_COLLECTION;
  return raw && ID.test(raw) && listCollections(viewer).some((c) => c.id === raw) ? raw : DEFAULT_COLLECTION;
}

/** Whose cards the page is showing, as the viewer reads it: "your", except a rater looking at the owner's ("the owner's"). */
export function whoseFor(viewer: Viewer, collection: string): string {
  if (viewer.kind === "guest") return "the sample";
  return viewer.kind === "rater" && collection !== viewer.id ? `${OWNER}'s` : "your";
}

export const collectionEnv = (id: string) => ({ TRANSMUTE_COLLECTION: id });
export const collectionJson = (id: string) => (id === DEFAULT_COLLECTION ? "collection.json" : `collection--${id}.json`);
export const collectionCsv = (id: string) => (id === DEFAULT_COLLECTION ? dataPath("collection.csv") : dataPath("collections", `${id}.csv`));
export const decksDir = (id: string) => (id === DEFAULT_COLLECTION ? dataPath("decks") : dataPath("decks", id));
