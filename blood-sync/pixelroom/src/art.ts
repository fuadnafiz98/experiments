export const WIDTH = 144
export const HEIGHT = 96

type Point = [number, number]

export function createArtwork() {
  const pixels = new Int32Array(WIDTH * HEIGHT)
  const rgb = (color: string) => Number.parseInt(color, 16)
  const isOnCanvas = (x: number, y: number) => x >= 0 && x < WIDTH && y >= 0 && y < HEIGHT
  let seed = 5382
  const dice = (limit: number) => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    return Math.floor(seed / 4294967296 * limit)
  }
  function dot(x: number, y: number, color: string) {
    if (isOnCanvas(x, y)) pixels[y * WIDTH + x] = rgb(color)
  }
  function box(x: number, y: number, w: number, h: number, color: string) {
    for (let dy = 0; dy < h; dy++) for (let dx = 0; dx < w; dx++) dot(x + dx, y + dy, color)
  }
  function poly(points: Point[], color: string) {
    const minY = Math.min(...points.map(p => p[1]))
    const maxY = Math.max(...points.map(p => p[1]))
    for (let y = minY; y <= maxY; y++) {
      const row = y + .5
      const hits: number[] = []
      for (let i = 0; i < points.length; i++) {
        const [ax, ay] = points[i]
        const [bx, by] = points[(i + 1) % points.length]
        if ((ay <= row && by > row) || (by <= row && ay > row)) hits.push(ax + (bx - ax) * (row - ay) / (by - ay))
      }
      hits.sort((a, b) => a - b)
      for (let i = 0; i < hits.length - 1; i += 2) box(Math.ceil(hits[i] - .5), y, Math.ceil(hits[i + 1] - .5) - Math.ceil(hits[i] - .5), 1, color)
    }
  }
  function line(a: Point, b: Point, color: string) {
    let [x, y] = a
    const [ex, ey] = b
    const dx = Math.abs(ex - x), dy = -Math.abs(ey - y)
    const sx = x < ex ? 1 : -1, sy = y < ey ? 1 : -1
    let error = dx + dy
    for (;;) {
      dot(x, y, color)
      if (x === ex && y === ey) break
      const next = error * 2
      if (next >= dy) { error += dy; x += sx }
      if (next <= dx) { error += dx; y += sy }
    }
  }

  // Color bands remain visible as intentional steps in the sky and water.
  const skies = ['497ba9','5086b2','588db7','6099c0','6ba5c6','76b0ca','84bbd0','95c6d5','a5d0d5','bad9d8']
  skies.forEach((color, i) => box(0, i * 5, WIDTH, 5, color))
  for (let i = 0; i < 123; i++) {
    const x = dice(WIDTH), y = dice(46), index = Math.floor(y / 5)
    if (y % 5 > 1) dot(x, y, skies[Math.min(index + 1, skies.length - 1)])
  }

  function disc(cx: number, cy: number, radius: number, color: string) {
    for (let y = -radius; y <= radius; y++) {
      for (let x = -radius; x <= radius; x++) {
        if (x * x + y * y <= radius * radius + 1) dot(cx + x, cy + y, color)
      }
    }
  }
  disc(111, 21, 12, '8cc2d0')
  disc(111, 21, 10, 'f6c889')
  disc(111, 20, 9, 'ffe6ab')
  box(106, 19, 11, 1, 'fff0ba')
  box(109, 16, 5, 1, 'fff1c8')

  const clouds: { x: number; y: number; shape: Point[] }[] = [
    { x: -7, y: 0, shape: [[0,14],[8,14],[8,12],[12,12],[12,10],[17,10],[17,7],[20,7],[20,5],[25,5],[25,7],[29,7],[29,9],[33,9],[33,11],[38,11],[38,13],[44,13],[44,14],[50,14],[50,18],[0,18]] },
    { x: 38, y: 3, shape: [[0,11],[6,11],[6,9],[11,9],[11,7],[14,7],[14,5],[18,5],[18,4],[22,4],[22,6],[25,6],[25,8],[30,8],[30,10],[37,10],[37,12],[42,12],[42,14],[0,14]] },
    { x: 117, y: 6, shape: [[0,9],[5,9],[5,7],[9,7],[9,5],[12,5],[12,3],[16,3],[16,1],[19,1],[19,2],[22,2],[22,4],[26,4],[26,6],[30,6],[30,8],[34,8],[34,11],[0,11]] },
    { x: 69, y: 13, shape: [[0,9],[5,9],[5,8],[9,8],[9,6],[13,6],[13,5],[19,5],[19,7],[22,7],[22,8],[27,8],[27,10],[33,10],[33,11],[0,11]] }
  ]
  for (const { x, y, shape } of clouds) {
    poly(shape.map(([dx, dy]) => [x + dx, y + dy + 2]), '99b9ca')
    poly(shape.map(([dx, dy]) => [x + dx, y + dy]), 'cee0db')
    poly(shape.map(([dx, dy]) => [x + dx, y + dy - 1]), 'f6eadb')
    box(x + 5, y + 13, 9, 1, 'fff1df')
  }
  box(1, 23, 13, 1, 'd5d9d4')
  box(5, 24, 21, 1, 'c3d6d5')
  box(32, 18, 8, 1, 'bbcfd0')
  box(125, 30, 19, 1, 'd4ded7')
  box(104, 30, 9, 1, 'e2d9c5')
  box(68, 11, 9, 1, 'd6dcd5')
  box(75, 12, 4, 1, 'c4d2d3')

  poly([[0,40],[9,31],[15,34],[27,23],[30,26],[34,20],[45,31],[50,29],[60,38],[71,27],[75,30],[87,22],[96,30],[103,33],[114,29],[122,35],[133,27],[144,33],[144,57],[0,57]], '8898b9')
  poly([[66,38],[87,22],[89,27],[92,28],[97,33],[103,33],[106,35],[113,37],[128,37],[133,27],[144,33],[144,56],[81,56]], 'a0a9c5')
  poly([[79,29],[87,22],[91,27],[94,29],[91,28],[89,30],[87,26],[85,28],[84,27],[82,30]], 'dae3df')
  poly([[25,29],[34,20],[36,23],[43,29],[40,28],[38,26],[36,27],[34,24],[31,28],[30,26]], 'c5d5db')

  poly([[0,48],[9,43],[17,37],[22,39],[37,25],[41,22],[50,30],[54,29],[62,38],[69,40],[77,34],[81,33],[89,38],[99,35],[108,27],[113,31],[118,32],[130,42],[144,31],[144,60],[0,60]], '5f789b')
  poly([[18,39],[37,25],[41,22],[39,30],[46,38],[43,41],[51,49],[35,52],[22,45],[8,50]], '7992aa')
  poly([[40,28],[41,22],[50,30],[54,29],[62,38],[59,39],[55,35],[51,36],[49,34],[45,35]], 'b1b8c5')
  poly([[31,32],[37,25],[41,22],[45,25],[49,30],[46,29],[44,27],[43,28],[48,34],[44,32],[41,29],[39,30],[38,28],[34,32]], 'e1e2d9')
  poly([[101,36],[108,27],[113,32],[116,33],[119,37],[115,35],[112,35],[109,31],[106,33],[105,32]], 'daecdf')
  poly([[108,32],[110,32],[119,40],[123,39],[129,43],[143,34],[144,46],[132,50],[121,46],[117,49],[112,41],[105,38]], '7188a8')
  poly([[2,49],[9,44],[23,47],[36,41],[48,43],[51,41],[62,47],[74,45],[87,47],[102,40],[116,44],[128,43],[144,46],[144,58],[0,58]], '596d90')
  poly([[0,40],[10,41],[25,49],[32,50],[40,48],[59,50],[78,54],[93,50],[107,45],[127,47],[144,40],[144,53],[144,58],[0,59]], '496480')

  const water = ['789cae','6b9cad','669cab','5f99a9','5697a6','4d96a3','4594a0','3c9097','378e8d','358b88','348682','307f7c','2d7975','2c716a','2e6866']
  water.forEach((color, i) => box(0, 51 + i * 3, WIDTH, 3, color))
  for (let i = 0; i < 510; i++) {
    const x = dice(WIDTH), y = 52 + dice(44), band = Math.floor((y - 51) / 3)
    const light = i % 4 === 0
    box(x, y, 1 + dice(y > 70 ? 9 : 5), 1, water[Math.max(0, Math.min(14, band + (light ? -2 : 1)))])
  }
  for (let i = 0; i < 48; i++) {
    const y = 56 + dice(31), w = 3 + dice(8), x = 56 + dice(38) - Math.floor(w / 2)
    box(x, y, w, 1, ['6eaaab','83b8b2','a4c7ba','d3d9bd'][dice(4)])
  }
  box(69, 62, 16, 1, 'b4cabb')
  box(63, 66, 13, 1, 'a2c6bb')
  box(74, 74, 20, 1, '96c0ae')
  box(64, 82, 16, 1, '72aea4')
  box(91, 56, 20, 1, '8aafb2')
  box(26, 63, 15, 1, '95b8b2')

  // Thin, uneven tree line and reflection separate the lake from the hills.
  for (let x = 0; x < WIDTH; x++) {
    const y = Math.floor(52 + 1.8 * Math.cos((x - 55) / 25) - .8 * Math.sin(x / 8))
    const color = ['344f6d','415d76','385670','46617b'][dice(4)]
    box(x, y - (1 + dice(5)), 1, 1 + dice(4), color)
    box(x, y - 2, 1, 3, color)
    box(x, y + 1, 1 + dice(4), 1, '517c94')
    if (x % 3 === 0) box(x, y + 2 + dice(3), 2 + dice(4), 1, '6793a4')
  }

  function pine(x: number, y: number, height: number, colors: string[]) {
    const wide = Math.max(2, Math.floor(height * .24))
    box(x, y - height, 1 + (height > 18 ? 1 : 0), height + 1, colors[0])
    for (let i = 0; i < 4; i++) {
      const tip = y - height + Math.round(height * i * .145)
      const floor = Math.round(tip + height * (.33 + i * .075))
      const half = Math.max(1, Math.round(wide * (.36 + i * .25)))
      poly([[x,tip],[x + half - 1,floor - 2],[x + half + 1,floor],[x + 1,floor - 1],[x - half,floor + 1],[x - half - 1,floor],[x - 2,floor - 4]], colors[0])
      poly([[x,tip + 2],[x + half,floor - 1],[x + 1,floor - 2],[x - 1,floor - 1],[x - half + 1,floor],[x - 2,floor - 4]], colors[1])
      if (height > 11) line([x,tip + 3], [x - Math.max(1, half - 1),floor - 1], colors[2])
      if (height > 20) box(x - half + 2, floor - 1, 2, 1, colors[2])
    }
  }
  for (let x = 1; x < 42; x += 2 + dice(3)) pine(x, 58 - Math.floor(x / 9), 4 + dice(8), ['2f5268','385e73','436882'])
  for (let x = 101; x < 145; x += 2 + dice(3)) pine(x, 55 + Math.floor((x - 101) / 9), 5 + dice(10), ['2f5266','3f6778','517989'])

  // Layered banks frame the lake while leaving an open channel through the painting.
  poly([[0,60],[6,58],[14,59],[18,61],[27,62],[28,65],[24,67],[33,69],[44,69],[47,73],[41,76],[40,80],[49,82],[58,84],[58,88],[64,91],[74,96],[0,96]], '263d46')
  poly([[0,62],[6,59],[14,60],[18,62],[25,63],[24,65],[19,66],[28,68],[33,70],[42,70],[44,72],[39,75],[37,76],[36,80],[47,83],[54,84],[55,87],[61,91],[66,96],[0,96]], '376755')
  poly([[0,73],[13,70],[19,73],[30,73],[37,75],[36,79],[31,82],[35,86],[49,87],[55,90],[57,96],[0,96]], '507954')
  poly([[0,85],[8,78],[13,79],[23,77],[30,80],[24,85],[32,90],[42,91],[52,96],[0,96]], '386354')
  poly([[0,91],[6,85],[18,84],[23,87],[20,90],[29,93],[37,96],[0,96]], '2c514a')

  poly([[144,51],[136,54],[130,56],[125,60],[113,62],[104,62],[98,64],[94,68],[87,71],[86,74],[92,78],[102,80],[106,82],[98,86],[94,90],[92,96],[144,96]], '283f47')
  poly([[144,53],[135,55],[131,58],[125,62],[111,63],[103,64],[98,66],[96,70],[89,72],[89,74],[94,76],[103,78],[109,82],[106,84],[102,84],[98,88],[97,93],[94,96],[144,96]], '4f7754')
  poly([[144,61],[137,62],[133,66],[124,66],[116,65],[107,66],[101,68],[101,71],[97,73],[105,76],[114,76],[120,73],[132,75],[144,76]], '73925a')
  poly([[144,78],[134,77],[129,79],[119,78],[113,80],[113,84],[107,88],[103,89],[102,94],[103,96],[144,96]], '3b6351')

  const banks = new Set(['376755','507954','386354','2c514a','4f7754','73925a','3b6351'].map(rgb))
  for (let i = 0; i < 490; i++) {
    const x = dice(WIDTH), y = 57 + dice(39)
    if (banks.has(pixels[y * WIDTH + x])) box(x, y, 1 + dice(3), 1, ['729365','64885d','436b52','355950','789764'][dice(5)])
  }
  for (const [x,y,w] of [[5,66,8],[20,67,5],[36,73,6],[18,78,11],[43,84,7],[52,91,5],[114,65,13],[101,72,8],[95,75,5],[104,80,7],[102,86,8],[112,89,6],[126,78,8]]) {
    box(x,y,w,1,'90a472')
    box(x + 1,y + 1,Math.max(1,w - 3),1,'56785d')
  }

  pine(6, 74, 31, ['233d46','2c5555','47746b'])
  pine(17, 72, 23, ['263f47','37625e','568277'])
  pine(26, 70, 14, ['2d4d52','3d6861','5c8777'])
  pine(32, 75, 13, ['284b52','3b635c','50766d'])
  pine(138, 72, 28, ['273e48','315957','517b68'])
  pine(130, 69, 19, ['2b474e','3a645e','5a8772'])
  pine(124, 66, 14, ['314f53','467165','61886c'])

  // Warm cabin, roof planes, logs, glazed windows, and stone footings.
  poly([[96,71],[100,69],[122,69],[132,74],[128,77],[111,77],[96,74]], '4b6154')
  box(101, 57, 27, 16, '473945')
  box(102, 59, 15, 13, 'a55c4a')
  box(117, 59, 10, 13, '82534b')
  poly([[111,60],[121,49],[129,59],[128,63],[117,62]], '764342')
  poly([[114,59],[121,51],[127,59],[127,62],[115,62]], 'ab644c')
  box(119, 56, 4, 3, '70484a')
  box(120, 56, 2, 2, 'eed18b')
  for (const y of [62, 65, 68, 71]) {
    box(102,y,15,1,'694649')
    box(117,y,10,1,'603e43')
    dot(102,y - 1,'cf845b')
    dot(126,y - 1,'a37055')
  }
  box(101,72,27,2,'413a46')
  for (let x = 101; x < 127; x += 4) box(x,72,2,1,'8d796f')
  box(107,50,4,9,'563d46')
  box(108,51,2,7,'ac6c58')
  box(106,49,6,2,'68444a')
  box(107,49,4,1,'d49c7a')
  poly([[98,61],[105,53],[109,51],[121,50],[116,55],[113,61]], '513744')
  poly([[98,60],[105,53],[110,52],[120,50],[115,55],[112,60]], 'c96b53')
  poly([[102,58],[108,53],[119,51],[113,58]], 'd77b5d')
  line([105,55],[117,53],'9e534e')
  line([102,57],[115,56],'a75a4f')
  line([100,59],[113,58],'ac554c')
  line([99,60],[113,60],'f09565')
  line([113,61],[121,51],'623943')
  line([121,50],[130,60],'593943')
  line([121,51],[128,60],'de8a60')
  box(105,62,7,6,'4e3b45')
  box(106,63,5,4,'f7c27a')
  box(107,63,3,1,'ffe5a0')
  box(108,63,1,4,'a36c52')
  box(106,65,5,1,'c58a60')
  box(104,68,9,1,'d58863')
  box(119,63,5,10,'473940')
  box(120,64,3,8,'694a4a')
  box(120,64,3,2,'d9a569')
  dot(122,69,'e8a96a')
  box(117,73,8,1,'a4826d')
  box(116,74,10,1,'68615b')
  poly([[120,74],[124,74],[125,77],[121,78],[119,80],[110,81],[108,80],[117,78]], '9d9771')
  box(115,79,6,1,'b6aa80')
  box(120,76,3,1,'beb08a')
  box(110,46,5,2,'aec3c2')
  box(112,44,6,2,'c4d3cb')
  box(116,42,8,2,'d4ddd1')
  box(119,41,7,1,'dce1d4')
  box(124,40,5,1,'d1ddd2')
  box(115,45,3,1,'e1e1ce')

  pine(4, 95, 29, ['243c43','2c554e','4c7765'])
  pine(12, 95, 23, ['293f47','356054','5d8166'])
  pine(141, 93, 30, ['233e44','2d574e','517d61'])
  pine(133, 95, 21, ['28464b','346156','668763'])

  function rock(x: number, y: number, size: number) {
    poly([[x - size,y],[x - size + 2,y - 3],[x + 1,y - 4],[x + size,y - 2],[x + size + 1,y + 1],[x - size,y + 2]], '35484e')
    poly([[x - size + 1,y - 1],[x - size + 2,y - 3],[x + 1,y - 4],[x + size,y - 2],[x + 1,y],[x - 1,y - 1]], '80908a')
    box(x - size + 2,y - 2,2,1,'a1a99a')
    box(x,y,Math.max(1,size - 1),1,'62716d')
  }
  ;([[29,87,5],[45,90,4],[39,77,3],[110,86,5],[127,84,4],[124,94,5],[97,73,3],[21,70,2]]).forEach(([x,y,size]) => rock(x,y,size))
  for (let i = 0; i < 58; i++) {
    const x = 1 + dice(WIDTH - 2), y = 70 + dice(25)
    if (!banks.has(pixels[y * WIDTH + x])) continue
    const shade = ['ebaa80','efc884','dd8c79','b7c58a','80a374'][dice(5)]
    box(x,y,2,1,shade)
    dot(x,y + 1,'355e4e')
    if (i % 3 === 0) dot(x + 1,y - 1,'f6d5a0')
  }
  for (const [x,y] of [[23,23],[28,20],[34,24],[95,18],[99,16]]) {
    dot(x,y,'3d526e'); dot(x + 1,y + 1,'3d526e'); box(x + 2,y,2,1,'3d526e')
  }
  return pixels
}
