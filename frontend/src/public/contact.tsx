import { EMAIL, Link, OPERATOR, SOURCE_URL } from './layout'
import { Section, TextPage } from './text'

export function Contact() {
  return (
    <TextPage current="/contact" title="Contact">
      <Section title="Write to us">
        <p>This ViewFlare is run by {OPERATOR}. Questions, complaints and requests about your data go to:</p>
        <p>
          <a className="text-xl font-semibold break-all underline" href={`mailto:${EMAIL}`}>
            {EMAIL}
          </a>
        </p>
        <p>
          If you have an account, write from the address you sign in with. If you do not, for instance about a comment of yours, say which channel and video.  Never send a password, a key or a token.
        </p>
      </Section>
      <Section title="The software">
        <p>
          A fault or an idea about ViewFlare itself can go to its <Link href={SOURCE_URL}>source code</Link> page.
          Do not put personal data there: it is public.
        </p>
      </Section>
    </TextPage>
  )
}
