import { useEffect, type ReactNode } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { Mark } from '../components/art';
import { ThemeToggle } from '../theme';

export const REPO = 'https://github.com/SannidhiSriram-06/perimeter';

const NAV = [
  ['/product', 'Product'],
  ['/architecture', 'Architecture'],
  ['/security', 'Security'],
  ['/docs', 'Docs'],
  ['/self-host', 'Self-host'],
  ['/open-source', 'Open source'],
] as const;

const FOOTER = [
  ['PRODUCT', [['/', 'Overview'], ['/product', 'How it works'], ['/architecture', 'Architecture'], ['/security', 'Security']]],
  ['DEVELOPERS', [['/docs', 'Documentation'], ['/self-host', 'Self-host'], [REPO, 'GitHub'], ['/docs#api', 'API reference']]],
  ['PROJECT', [
    ['/open-source', 'Open source'],
    [`${REPO}/blob/main/CONTRIBUTING.md`, 'Contributing'],
    [`${REPO}/blob/main/SECURITY.md`, 'Security policy'],
    [`${REPO}/blob/main/LICENSE`, 'MIT license'],
  ]],
] as const;

const footLink = { display: 'block', fontSize: 15, lineHeight: '20px', padding: '6px 0' } as const;

function SiteHeader() {
  return (
    <header className="hd">
      <div className="wrap hd-in">
        <Link className="brand" to="/"><Mark /><span className="wm">PERIMETER</span></Link>
        <nav className="nav" aria-label="Primary">
          {NAV.map(([to, label]) => (
            <NavLink key={to} to={to} className={({ isActive }) => (isActive ? 'on' : undefined)}>{label}</NavLink>
          ))}
        </nav>
        <div className="hd-r">
          <a className="btn hide-s" href={REPO}>GitHub</a>
          <ThemeToggle />
          <Link className="btn" to="/login">Sign in</Link>
          <Link className="btn btn-i hide-s" to="/docs">Get started</Link>
        </div>
      </div>
    </header>
  );
}

function SiteFooter() {
  return (
    <footer className="ft">
      <div className="wrap" style={{ paddingTop: 72, paddingBottom: 40, minHeight: 520, display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: 48 }}>
        <div className="grid-r" style={{ display: 'grid', gridTemplateColumns: 'minmax(0,7fr) minmax(0,5fr)', gap: 48 }}>
          <div className="display foot-word" style={{ fontSize: 104, lineHeight: 0.9, textTransform: 'uppercase', letterSpacing: '-.04em' }}>
            Watch<br />every edge.<br /><span style={{ color: 'var(--signal)' }}>From inside.</span>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3,minmax(0,1fr))', gap: 24, paddingTop: 8 }}>
            {FOOTER.map(([heading, links]) => (
              <div key={heading}>
                <div className="lab" style={{ marginBottom: 20 }}>{heading}</div>
                {links.map(([to, label]) =>
                  to.startsWith('http') ? (
                    <a key={label} href={to} style={footLink}>{label}</a>
                  ) : (
                    <Link key={label} to={to} style={footLink}>{label}</Link>
                  ),
                )}
              </div>
            ))}
          </div>
        </div>
        <div>
          <div style={{ display: 'flex', height: 10, border: '1px solid var(--inv-fg)', marginBottom: 24 }} aria-hidden="true">
            <div style={{ flex: 80 }} />
            <div style={{ flex: 15, background: 'var(--inv-fg)' }} />
            <div style={{ flex: 5, background: 'var(--signal)' }} />
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="lab">© 2026 PERIMETER CONTRIBUTORS &nbsp;·&nbsp; MIT LICENSE</span>
            <span className="lab">SELF-HOSTED INCIDENT CORRELATION</span>
          </div>
        </div>
      </div>
    </footer>
  );
}

/** Scroll to the top on a new page, or to the #section a link names. */
function useScrollOnNavigate() {
  const { pathname, hash } = useLocation();
  useEffect(() => {
    const target = hash ? document.getElementById(hash.slice(1)) : null;
    if (target) target.scrollIntoView();
    else window.scrollTo?.(0, 0);
  }, [pathname, hash]);
}

/** One public page: header, the numbered strip, the page's sections, then the footer. */
export default function SitePage({ step, children }: Readonly<{ step: string; children: ReactNode }>) {
  useScrollOnNavigate();
  return (
    <>
      <SiteHeader />
      <div className="strip">
        <div className="wrap strip-in">
          <span className="lab"><b>PRM</b> &nbsp; INCIDENT CORRELATION FOR KUBERNETES</span>
          <span className="lab">{step}</span>
        </div>
      </div>
      <main>{children}</main>
      <SiteFooter />
    </>
  );
}
