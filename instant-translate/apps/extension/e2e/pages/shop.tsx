/* @jsxRuntime automatic */
/**
 * A dense German electronics shop, rendered on the server and hydrated with React like the big
 * German shop sites. Used to check that translated pages keep working: filters, sorting, the cart,
 * menus, tooltips, a live countdown and "load more" all change the DOM after translation.
 */
import { useEffect, useState } from "react"

const BRANDS = ["Samsung", "Sony", "LG", "Philips", "Bosch", "Siemens", "Miele", "Apple", "Lenovo", "Asus", "Medion", "Grundig"]
const KINDS = [
  ["Fernseher", "Bildschirmdiagonale"],
  ["Waschmaschine", "Fassungsvermögen"],
  ["Kühlschrank", "Nutzinhalt"],
  ["Notebook", "Arbeitsspeicher"],
  ["Kopfhörer", "Akkulaufzeit"],
  ["Kaffeevollautomat", "Wassertank"],
  ["Staubsauger", "Saugleistung"],
  ["Smartphone", "Speicherplatz"],
] as const
const FEATURES = [
  "Energieeffizienzklasse B mit niedrigem Stromverbrauch",
  "Inklusive kostenloser Lieferung und Altgeräte-Mitnahme",
  "Zwei Jahre Herstellergarantie ohne Aufpreis",
  "Besonders leiser Betrieb auch bei voller Leistung",
  "Einfache Bedienung über die App auf Ihrem Smartphone",
  "Kompatibel mit allen gängigen Sprachassistenten",
  "Hochwertiges Gehäuse aus gebürstetem Aluminium",
  "Schnellladefunktion für den Alltag unterwegs",
  "Automatische Abschaltung zum Schutz vor Überhitzung",
  "Lieferumfang enthält Netzteil und Bedienungsanleitung",
  "Ideal für kleine Wohnungen und Singlehaushalte",
  "Mit Kindersicherung und Fehlerdiagnose",
]
const MENU = [
  ["Computer & Büro", ["Notebooks", "Tablets", "Monitore", "Drucker", "Tastaturen", "Mäuse", "Speichermedien", "Netzwerk", "Software", "Büromöbel"]],
  ["TV & Audio", ["Fernseher", "Soundbars", "Kopfhörer", "Lautsprecher", "Beamer", "Receiver", "Plattenspieler", "Radios", "Zubehör", "Kabel"]],
  ["Haushalt & Küche", ["Waschmaschinen", "Trockner", "Kühlschränke", "Geschirrspüler", "Backöfen", "Mikrowellen", "Kaffeemaschinen", "Staubsauger", "Bügeleisen", "Wasserkocher"]],
  ["Smartphones", ["Apple iPhone", "Samsung Galaxy", "Handyhüllen", "Ladegeräte", "Smartwatches", "Tarife", "Powerbanks", "Displayschutz", "Halterungen", "Gebrauchte Geräte"]],
  ["Gaming", ["Konsolen", "Spiele", "Controller", "Gaming-Stühle", "Headsets", "Grafikkarten", "Prozessoren", "Gutscheine", "Virtuelle Realität", "Streaming"]],
  ["Angebote", ["Prospekt", "Tagesangebote", "Gutscheine", "Restposten", "Ausstellungsstücke", "Finanzierung", "Studentenrabatt", "Newsletter", "Gewinnspiele", "Clubvorteile"]],
] as const

export interface Product {
  id: number
  brand: string
  name: string
  kind: string
  price: number
  rating: number
  reviews: number
  features: string[]
  delivery: string
  stock: number
}

export function makeProducts(start: number, count: number): Product[] {
  return Array.from({ length: count }, (_, k) => {
    const i = start + k
    const [kind, measure] = KINDS[i % KINDS.length]!
    const brand = BRANDS[(i * 7) % BRANDS.length]!
    return {
      id: i,
      brand,
      kind,
      name: `${brand} ${kind} Serie ${100 + i} mit ${measure} ${20 + (i % 9) * 5}`,
      price: 99 + ((i * 7919) % 2400),
      rating: 30 + ((i * 13) % 20),
      reviews: 5 + ((i * 31) % 900),
      features: [0, 1, 2].map((f) => FEATURES[(i + f * 5) % FEATURES.length]!),
      delivery: i % 3 === 0 ? "Lieferung morgen, kostenlos" : i % 3 === 1 ? "Abholung im Markt in 30 Minuten" : "Lieferung in 2–3 Werktagen",
      stock: (i * 3) % 7,
    }
  })
}

const euro = (value: number) => value.toLocaleString("de-DE", { minimumFractionDigits: 2 }) + " €"

function Countdown() {
  const [left, setLeft] = useState(2 * 3600 + 13 * 60 + 45)
  useEffect(() => {
    const timer = setInterval(() => setLeft((s) => s - 1), 1000)
    return () => clearInterval(timer)
  }, [])
  const pad = (n: number) => String(n).padStart(2, "0")
  return (
    <p className="countdown">
      Angebot endet in {pad(Math.floor(left / 3600))}:{pad(Math.floor(left / 60) % 60)}:{pad(left % 60)}
    </p>
  )
}

export function Shop({ initial }: { initial: Product[] }) {
  const [products, setProducts] = useState(initial)
  const [brands, setBrands] = useState<string[]>([])
  const [sort, setSort] = useState("Beliebtheit")
  const [cart, setCart] = useState<Record<number, number>>({})
  const [openMenu, setOpenMenu] = useState<number | null>(null)
  const [cartOpen, setCartOpen] = useState(false)
  const [cookies, setCookies] = useState(true)

  const count = Object.values(cart).reduce((a, b) => a + b, 0)
  const total = Object.entries(cart).reduce((sum, [id, n]) => sum + n * (products.find((p) => p.id === +id)?.price ?? 0), 0)
  let shown = brands.length ? products.filter((p) => brands.includes(p.brand)) : products
  if (sort === "Preis aufsteigend") shown = [...shown].sort((a, b) => a.price - b.price)
  if (sort === "Preis absteigend") shown = [...shown].sort((a, b) => b.price - a.price)
  if (sort === "Beste Bewertung") shown = [...shown].sort((a, b) => b.rating - a.rating)

  return (
    <div className="shop">
      <header>
        <a className="logo" href="#" title="Zur Startseite">Elektromarkt</a>
        <input className="search" type="search" placeholder="Wonach suchen Sie?" aria-label="Produktsuche" />
        <button className="cart-button" data-testid="cart" data-count={count} onClick={() => setCartOpen(!cartOpen)} title="Warenkorb öffnen">
          Warenkorb ({count} Artikel)
        </button>
        <nav>
          {MENU.map(([label, links], m) => (
            <div key={label} className="menu" onMouseEnter={() => setOpenMenu(m)} onMouseLeave={() => setOpenMenu(null)}>
              <button className="menu-button" data-menu={m} onClick={() => setOpenMenu(openMenu === m ? null : m)}>{label}</button>
              {openMenu === m && (
                <ul className="flyout" role="menu">
                  {links.map((link) => <li key={link} role="menuitem"><a href="#">{link}</a></li>)}
                </ul>
              )}
            </div>
          ))}
        </nav>
      </header>

      {cartOpen && (
        <aside className="cart" role="dialog" aria-label="Ihr Warenkorb">
          <h2>Ihr Warenkorb</h2>
          {count === 0 ? <p className="empty">Ihr Warenkorb ist leer.</p> : (
            <ul>
              {Object.entries(cart).map(([id, n]) => {
                const product = products.find((p) => p.id === +id)!
                return (
                  <li key={id}>
                    {n} × {product.name}
                    <button className="remove" onClick={() => setCart(({ [+id]: _, ...rest }) => rest)}>Entfernen</button>
                  </li>
                )
              })}
            </ul>
          )}
          <p className="total">Gesamtsumme: <strong>{euro(total)}</strong> inklusive Mehrwertsteuer</p>
        </aside>
      )}

      <p className="breadcrumb"><a href="#">Startseite</a> › <a href="#">Elektronik</a> › Alle Produkte</p>
      <h1>Alle Produkte im Angebot</h1>
      <Countdown />

      <div className="layout">
        <aside className="filters">
          <h2>Filter</h2>
          <fieldset>
            <legend>Marke</legend>
            {BRANDS.map((brand) => (
              <label key={brand}>
                <input type="checkbox" data-brand={brand} checked={brands.includes(brand)}
                  onChange={() => setBrands((b) => (b.includes(brand) ? b.filter((x) => x !== brand) : [...b, brand]))} />
                {brand} ({products.filter((p) => p.brand === brand).length})
              </label>
            ))}
          </fieldset>
          <label className="sort">
            Sortieren nach
            <select value={sort} onChange={(e) => setSort(e.target.value)}>
              <option>Beliebtheit</option>
              <option>Preis aufsteigend</option>
              <option>Preis absteigend</option>
              <option>Beste Bewertung</option>
            </select>
          </label>
          <p className="result-count">{shown.length} Produkte gefunden</p>
        </aside>

        <ul className="grid">
          {shown.map((p) => (
            <li key={p.id} className="product" data-id={p.id} data-brand={p.brand} data-price={p.price}>
              <h3><a href="#">{p.name}</a></h3>
              <p className="rating" title={`${(p.rating / 10).toFixed(1).replace(".", ",")} von 5 Sternen`}>
                {(p.rating / 10).toFixed(1).replace(".", ",")} von 5 Sternen ({p.reviews} Bewertungen)
              </p>
              <ul className="features">{p.features.map((f) => <li key={f}>{f}</li>)}</ul>
              <p className="price">{euro(p.price)}</p>
              <p className="delivery">{p.delivery}</p>
              <p className="stock">{p.stock === 0 ? "Derzeit nicht verfügbar" : <>Nur noch <b>{p.stock}</b> Stück auf Lager</>}</p>
              <button className="add" data-add={p.id} title="Dieses Produkt in den Warenkorb legen" disabled={p.stock === 0}
                onClick={() => setCart((c) => ({ ...c, [p.id]: (c[p.id] ?? 0) + 1 }))}>
                In den Warenkorb
              </button>
            </li>
          ))}
        </ul>
      </div>
      <button className="more" onClick={() => setProducts((list) => [...list, ...makeProducts(list.length, 48)])}>
        Weitere Produkte laden
      </button>

      <form className="newsletter" onSubmit={(e) => { e.preventDefault(); (window as unknown as { submitted: string }).submitted = new URLSearchParams(new FormData(e.currentTarget, (e.nativeEvent as SubmitEvent).submitter) as unknown as string).toString() }}>
        <h2>Newsletter abonnieren</h2>
        <label>Anrede
          <select name="anrede"><option>Frau</option><option>Herr</option><option>Divers</option></select>
        </label>
        <input name="email" type="email" placeholder="Ihre E-Mail-Adresse" />
        <input type="submit" name="aktion" value="Jetzt anmelden" />
      </form>

      <footer>
        {["Service", "Unternehmen", "Rechtliches"].map((group) => (
          <section key={group}>
            <h2>{group}</h2>
            <ul>
              {["Hilfe und Kontakt", "Versand und Lieferung", "Rückgabe und Umtausch", "Zahlungsarten", "Garantieverlängerung", "Reparaturservice", "Filialfinder", "Karriere", "Impressum", "Datenschutz", "Allgemeine Geschäftsbedingungen", "Barrierefreiheit"].map((link) => (
                <li key={link}><a href="#">{link}</a></li>
              ))}
            </ul>
          </section>
        ))}
      </footer>

      {cookies && (
        <div className="cookies" role="dialog" aria-label="Cookie-Einstellungen">
          <p>Wir verwenden Cookies, um Ihnen das beste Einkaufserlebnis zu bieten. Sie können Ihre Auswahl jederzeit ändern.</p>
          <button className="accept" onClick={() => setCookies(false)}>Alle akzeptieren</button>
        </div>
      )}
    </div>
  )
}
