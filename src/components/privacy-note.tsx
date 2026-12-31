/** What a visitor is told about their data, in every page's footer (#privacy, where /privacy goes). Keep it true: change it
 * when src/lib/analytics.ts records something else. on: Amplitude runs (AMPLITUDE_API_KEY is set). */
export function PrivacyNote({ on }: { on: boolean }) {
  return (
    <>
      Transmute is a personal project.{" "}
      {on && (
        <>
          I use Amplitude analytics and session replay to help find bugs and improvements. Sessions may be recorded,
          including what you type, your IP address and rough location.{" "}
        </>
      )}
      I don&rsquo;t sell your data. If you leave your email, I only use it to tell you when Transmute opens.
    </>
  );
}
