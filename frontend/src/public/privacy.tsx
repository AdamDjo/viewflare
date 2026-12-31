import {
  BACKUP_DAYS,
  COUNTRY,
  EMAIL,
  GOOGLE_PERMISSIONS_URL,
  GOOGLE_PRIVACY_URL,
  Link,
  OPERATOR,
  SOURCE_URL,
  YOUTUBE_TERMS_URL,
} from './layout'
import { Section, TextPage } from './text'

// Every sentence here says what the code does: change them together, and the date in layout.tsx.
export function Privacy() {
  return (
    <TextPage current="/privacy" title="Privacy policy" dated>
      <Section title="Who runs this service">
        <p>
          This ViewFlare is run by {OPERATOR}, in {COUNTRY} ("we"). To ask a question or complain about your
          data, write to <a className="underline" href={`mailto:${EMAIL}`}>{EMAIL}</a>.
        </p>
        <p>
          ViewFlare is <Link href={SOURCE_URL}>open source software</Link>. This policy covers this service only,
          not copies that other people run.
        </p>
      </Section>

      <Section title="YouTube and Google">
        <p>
          ViewFlare uses YouTube API Services. By using its YouTube features you agree to be bound by the{' '}
          <Link href={YOUTUBE_TERMS_URL}>YouTube Terms of Service</Link>. Google's own handling of your data is
          described in the <Link href={GOOGLE_PRIVACY_URL}>Google Privacy Policy</Link>.
        </p>
        <p>
          ViewFlare's use of information received from Google APIs will adhere to{' '}
          <Link href="https://developers.google.com/terms/api-services-user-data-policy">
            Google API Services User Data Policy
          </Link>
          , including the Limited Use requirements.
        </p>
      </Section>

      <Section title="Signing in">
        <p>
          You sign in with Google. We ask for three permissions: <code>openid</code>, <code>email</code> and{' '}
          <code>profile</code>. We keep your Google account ID, your email address and your name, to open your
          account and to tell you apart from other people. We do not keep the Google tokens of the sign-in.
        </p>
        <ul>
          <li>A session lasts 14 days. We keep only a fingerprint of its key.</li>
          <li>
            To limit repeated attempts, we keep the IP address of a sign-in attempt for about 15 minutes.
          </li>
          <li>
            We keep your answer, and its date, to the question whether you want news about ViewFlare.
          </li>
        </ul>
      </Section>

      <Section title="YouTube channels">
        <h3>Public information</h3>
        <p>
          For a channel you add, connected or not, we read with our own YouTube key what anyone can see: the
          channel's ID, name, handle, description, pictures and subscriber count; each video's title, date,
          thumbnail, length, views, likes and number of comments. We also read comments, and keep those still
          waiting for an answer: the author's name, the text, the date and the likes.
        </p>
        <h3>What you allow when you connect a channel</h3>
        <p>Connecting is optional and separate from signing in. Each permission is read-only:</p>
        <ul>
          <li>
            <code>youtube.readonly</code>: to check which channel is yours, and to show your scheduled videos
            (title, publishing time, thumbnail, length) in the calendar.
          </li>
          <li>
            <code>yt-analytics.readonly</code>: to show views, watch time, share of each video watched,
            subscribers gained and lost, shares, traffic sources, search terms, retention curves, thumbnail
            impressions and click-through rate, and which videos are Shorts.
          </li>
          <li>
            <code>yt-analytics-monetary.readonly</code>, only if you turn real revenue on for a channel: to show
            its estimated revenue per day.
          </li>
        </ul>
        <p>
          For impressions and click-through rate, ViewFlare asks YouTube to prepare daily reports about your
          channel (two "reporting jobs"). Those requests are the only things it creates in your account: it never
          posts, replies, edits or deletes anything on your channel. ViewFlare does not remove them when you
          disconnect; without your access it can no longer read what they produce.
        </p>
        <p>
          We store the figures above, and the access tokens Google gives for the channel encrypted. We use them
          only to show you your dashboard, your advice and, if you set it up, your daily summary. To turn real
          revenue off again, disconnect the channel.
        </p>
        <h3>How long</h3>
        <ul>
          <li>
            As long as your account exists. A channel cannot be removed on its own. Archiving it stops its
            updates but keeps everything, its access tokens and waiting comments included: disconnect it first
            if you do not want that.
          </li>
          <li>
            A video's first week is kept hour by hour, and so are the last 7 days; the rest of its history is
            thinned to one point a day. Former titles and thumbnails are kept, to show what changed.
          </li>
          <li>
            The record and history of a video removed from YouTube are erased about 30 days after we notice, at
            the next update of the channel. Figures read about it through a connected channel, such as
            retention or search terms, can stay until you disconnect.
          </li>
        </ul>
      </Section>

      <Section title="If you commented on a video">
        <p>
          When a channel followed here receives a comment that waits for an answer, we store your name, your
          comment, its date and its likes, even if you have no account. It goes when a later update shows it
          answered, or when the channel is disconnected or its owner's account deleted; while the channel is
          archived or comments are switched off, it stays. Write to us to have it erased.
        </p>
      </Section>

      <Section title="TikTok and Instagram">
        <p>
          On a service used online, TikTok and Instagram accounts cannot be connected today, so nothing is read
          from them for you. If you paste a TikTok or Instagram link on a channel, we keep the link.
        </p>
        <p>
          Where an account is connected on the computer running ViewFlare, it reads the account's name and
          pictures and its videos or posts, with their views, likes, comments and shares, and for Instagram also
          reach, saves and watch time. Disconnecting erases the tokens (TikTok is also asked to revoke them) and
          Instagram's reach, saves, shares and watch time; videos, posts and their other figures stay until the
          account is deleted. Access given to Instagram is removed in Instagram's own settings.
        </p>
      </Section>

      <Section title="Email and Discord">
        <p>
          The mailbox that counts unread emails belongs to whoever runs the server, and only they see it. An
          email address you type on a channel is stored with the channel.
        </p>
        <p>
          If you add your own Discord webhook, we store it encrypted and send it a daily summary: channel names,
          video titles and links, view figures, how recent videos are doing (which can draw on the figures of a
          connected channel) and how many comments and emails wait. Discord then handles that message under its
          own policy. Remove the webhook in Settings to stop.
        </p>
      </Section>

      <Section title="Cookies and storage in your browser">
        <p>Only what the app needs. No advertising, no tracking, no analytics, so there is no cookie banner.</p>
        <ul>
          <li>A session cookie, to stay signed in (14 days).</li>
          <li>A cookie used while you sign in with Google (10 minutes).</li>
          <li>A cookie remembering whether the menu is open (7 days).</li>
          <li>
            In your browser's storage: your appearance choices, that you closed the setup assistant, and, until
            you have signed in, your invitation link.
          </li>
        </ul>
        <p>
          Channel pictures and thumbnails are loaded by your browser straight from YouTube, TikTok or Instagram,
          which then see your IP address.
        </p>
      </Section>

      <Section title="Who can see your data">
        <ul>
          <li>You. Other people who use this service see nothing of yours.</li>
          <li>
            We see, in the app, your name and email address, your limits and how much of them you use, and
            whether your updates fail.
          </li>
          <li>
            We run the server, so we are technically able to read what is stored on it. Sign-in tokens are
            encrypted, but the server holds the key; figures and comments are not encrypted in the database. We
            do not look at your data unless you ask us to, or it is necessary for security, to fix a fault or to
            obey the law.
          </li>
        </ul>
      </Section>

      <Section title="What we share">
        <p>
          We do not sell your data, show advertising, or use it to build profiles, decide on credit or train any
          AI model. Data leaves the server only:
        </p>
        <ul>
          <li>in requests to YouTube, Google and the other networks, to read your figures;</li>
          <li>to Discord, if you add a webhook;</li>
          <li>
            to the providers that host the server or carry its traffic, which handle it only to run the service;
          </li>
          <li>when the law requires it.</li>
        </ul>
        <p>A public channel followed by two people may be read once and used for both.</p>
      </Section>

      <Section title="Disconnecting, withdrawing access, deleting">
        <h3>Disconnect a YouTube channel</h3>
        <p>
          In the channel's menu, while YouTube is on and the channel is not archived. The tokens are erased at
          once, with the figures read through them (Studio figures, revenue, scheduled videos and waiting
          comments). We then ask Google to revoke the access, unless someone else here has the same channel
          connected. If Google cannot be reached, we keep only the encrypted token and try again for up to 7
          days. The channel, its public figures and their history stay and keep being updated.
        </p>
        <h3>Withdraw access at Google</h3>
        <p>
          You can also remove ViewFlare on{' '}
          <Link href={GOOGLE_PERMISSIONS_URL}>Google's security settings page</Link>. We ask Google once a day,
          while YouTube is switched on in your settings, whether access still stands. 7 days after we find it
          withdrawn, the figures read through it are erased, unless you connect the channel again. Public figures
          stay. To erase everything, delete your account.
        </p>
        <h3>Get a copy</h3>
        <p>"My account", then "Export", gives one file of your data, without tokens or keys.</p>
        <h3>Delete your account</h3>
        <p>
          "My account", then "Delete my account", erases your account and everything in it at once, and asks
          YouTube and TikTok to revoke the access you gave (retried for up to 7 days, keeping only the encrypted
          token meanwhile). Deleting data here changes nothing on YouTube, TikTok or Instagram: delete it there
          if you want it gone there.
        </p>
        <h3>If we remove your access</h3>
        <p>
          You are signed out and your updates stop. Your data is erased 7 days later, unless you are invited
          again. If you want a copy, or want it erased sooner, write to us: we invite you back so that you can
          do it yourself.
        </p>
      </Section>

      <Section title="Backups and logs">
        <p>
          Backups of the database are kept for at most {BACKUP_DAYS} days. Data you erase remains in them until
          they expire. If a backup ever has to be restored, data erased since it was made can come back: write to
          us and we erase it again.
        </p>
        <p>
          The server writes technical logs, which can hold IP addresses, the addresses asked for and errors.
          The software sets no fixed period for them. A record of erasures that names nobody is kept for 90 days.
        </p>
      </Section>

      <Section title="Security">
        <p>
          Connections to this service use HTTPS. Sign-in tokens of your channels are encrypted. Each person's
          data is kept apart by the application and again by the database.
        </p>
      </Section>

      <Section title="Your rights and changes">
        <p>
          Depending on where you live, you can ask to see, correct or erase your data, object to its use, and
          complain to your data protection authority. ViewFlare is not for people under 18.
        </p>
        <p>
          When this policy changes, we change the date above. If we want to use your data in a new way, we will
          tell you and ask before doing it.
        </p>
      </Section>
    </TextPage>
  )
}
