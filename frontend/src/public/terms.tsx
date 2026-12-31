import { COUNTRY, EMAIL, Link, OPERATOR, SOURCE_URL, YOUTUBE_TERMS_URL } from './layout'
import { Section, TextPage } from './text'

export function Terms() {
  return (
    <TextPage current="/terms" title="Terms of use" dated>
      <Section title="The service">
        <p>
          This ViewFlare is run by {OPERATOR}, in {COUNTRY}. It shows the figures of your channels. By signing in
          and using it you accept these terms and the <Link href="/privacy">privacy policy</Link>.
        </p>
      </Section>
      <Section title="YouTube">
        <p>
          ViewFlare uses YouTube API Services. By using ViewFlare, you agree to be bound by the{' '}
          <Link href={YOUTUBE_TERMS_URL}>YouTube Terms of Service</Link>.
        </p>
      </Section>
      <Section title="Invitation and account">
        <p>
          Accounts are by invitation. You must be 18 or older. Your account is for you: do not share it or your
          invitation link. Only connect channels you own or are allowed to manage.
        </p>
      </Section>
      <Section title="No guarantee">
        <p>
          The service is provided as it is. Figures can be late, incomplete or wrong, and advice is not a promise
          of results: check what matters in the platform's own tools. The service can be interrupted, limited or
          stopped, and data can be lost. Keep your own copy of what you need. As far as the law allows, we are
          not liable for losses that follow from using it.
        </p>
      </Section>
      <Section title="What is not allowed">
        <ul>
          <li>Breaking the law, or the terms of YouTube or of another network you connect.</li>
          <li>Reading accounts you have no right to read.</li>
          <li>Attacking, overloading or probing the service, or getting around its limits.</li>
          <li>Selling access to it, or using it to collect data about other people.</li>
        </ul>
      </Section>
      <Section title="How it ends">
        <p>
          You can stop at any time and delete your account in the app. We can remove your access, for instance if
          you break these terms, or stop the service. The privacy policy says what is then erased and when.
        </p>
      </Section>
      <Section title="Changes, law and contact">
        <p>
          We can change these terms; the date above then changes, and we tell you about an important change. The
          law of {COUNTRY} applies, without taking away rights your own country's law gives you. Write to{' '}
          <a className="underline" href={`mailto:${EMAIL}`}>{EMAIL}</a>.
        </p>
        <p>
          The software itself is <Link href={SOURCE_URL}>open source</Link>, under the AGPL-3.0 licence.
        </p>
      </Section>
    </TextPage>
  )
}
