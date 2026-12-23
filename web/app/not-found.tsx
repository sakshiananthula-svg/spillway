import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-xl px-6 py-32 text-center">
      <p className="font-mono text-sm text-dead">404 · message not found</p>
      <h1 className="mt-3 text-3xl font-semibold">This page went over the spillway.</h1>
      <Link href="/" className="mt-6 inline-block text-water hover:underline">Back to the overview</Link>
    </div>
  );
}
