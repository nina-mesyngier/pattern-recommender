export default function Home() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center p-8 bg-gray-50">
      <div className="w-full max-w-sm rounded-2xl bg-white p-10 shadow-md text-center">
        <h1 className="mb-2 text-2xl font-bold tracking-tight">Pattern Recommender</h1>
        <p className="mb-8 text-sm text-gray-500">
          Log in with your Ravelry account to get personalised pattern recommendations
          based on your favourites, library, and ratings.
        </p>
        <a
          href="/api/auth/login"
          className="inline-block rounded-lg bg-rose-600 px-6 py-3 text-sm font-semibold text-white hover:bg-rose-700 transition-colors"
        >
          Log in with Ravelry
        </a>
      </div>
    </main>
  );
}
