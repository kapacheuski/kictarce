// Board → STEP (ISO 10303-21, AP214) assembly, built in the browser.
//
// The board is written as a faceted solid (planar faces with polygon loops:
// outline, cutouts and pad holes). Each footprint STEP model is embedded once
// (entities renumbered) and instanced under the root assembly with its KiCad
// placement, using the standard AP214 assembly structure
// (NEXT_ASSEMBLY_USAGE_OCCURRENCE + CONTEXT_DEPENDENT_SHAPE_REPRESENTATION).

export type Vec2 = [number, number];
export type Vec3 = [number, number, number];

export interface StepBoard {
  /** Outer loops (Y up, mm) with their hole loops (cutouts and drills). */
  outers: { loop: Vec2[]; holes: Vec2[][] }[];
  thickness: number;
  /** Board body colour (0..1). */
  color: Vec3;
}

export interface StepInstance {
  ref: string;
  /** STEP file contents. */
  key: string;
  /** Placement: origin and rotated X / Z axes in STEP space (mm, board bottom at z = 0). */
  origin: Vec3;
  xAxis: Vec3;
  zAxis: Vec3;
}

export interface ParsedStepPart {
  /** DATA section statements, ids starting at 1 (renumber with an offset). */
  statements: string[];
  maxId: number;
  rootProductDefinition: number;
  rootShapeRepresentation: number;
}

// --- tokenizer ---------------------------------------------------------------

/** Remove STEP block comments outside quoted strings ('' escapes). */
function stripComments(data: string): string {
  if (!data.includes('/*')) return data;
  const out: string[] = [];
  let i = 0;
  let last = 0;
  const n = data.length;
  while (i < n) {
    const c = data.charCodeAt(i);
    if (c === 39) {
      i++;
      while (i < n) {
        if (data.charCodeAt(i) === 39) {
          if (data.charCodeAt(i + 1) === 39) {
            i += 2;
            continue;
          }
          break;
        }
        i++;
      }
      i++;
      continue;
    }
    if (c === 47 && data.charCodeAt(i + 1) === 42) {
      out.push(data.slice(last, i), ' ');
      const end = data.indexOf('*/', i + 2);
      i = end < 0 ? n : end + 2;
      last = i;
      continue;
    }
    i++;
  }
  out.push(data.slice(last));
  return out.join('');
}

/** Split a STEP DATA section into statements at `;` outside quoted strings. */
function splitStatements(data: string): string[] {
  data = stripComments(data);
  const out: string[] = [];
  let start = 0;
  let i = 0;
  const n = data.length;
  while (i < n) {
    const c = data.charCodeAt(i);
    if (c === 39) {
      i++;
      while (i < n) {
        if (data.charCodeAt(i) === 39) {
          if (data.charCodeAt(i + 1) === 39) {
            i += 2;
            continue;
          }
          break;
        }
        i++;
      }
      i++;
      continue;
    }
    if (c === 59) {
      const stmt = data.slice(start, i).trim();
      if (stmt) out.push(stmt);
      start = i + 1;
    }
    i++;
  }
  return out;
}

/** Apply `fn` to every `#123` reference outside strings. */
function mapRefs(stmt: string, fn: (id: number) => number): string {
  let out = '';
  let i = 0;
  let last = 0;
  const n = stmt.length;
  while (i < n) {
    const c = stmt.charCodeAt(i);
    if (c === 39) {
      i++;
      while (i < n) {
        if (stmt.charCodeAt(i) === 39) {
          if (stmt.charCodeAt(i + 1) === 39) {
            i += 2;
            continue;
          }
          break;
        }
        i++;
      }
      i++;
      continue;
    }
    if (c === 35 /* # */) {
      let j = i + 1;
      while (j < n && stmt.charCodeAt(j) >= 48 && stmt.charCodeAt(j) <= 57) j++;
      if (j > i + 1) {
        out += stmt.slice(last, i) + '#' + fn(Number(stmt.slice(i + 1, j)));
        last = j;
        i = j;
        continue;
      }
    }
    i++;
  }
  return out + stmt.slice(last);
}

function refsOf(stmt: string): number[] {
  const refs: number[] = [];
  mapRefs(stmt, (id) => {
    refs.push(id);
    return id;
  });
  return refs;
}

/** Parse one STEP file into renumbered statements plus its root product. */
export function parseStepPart(text: string): ParsedStepPart {
  const dataStart = text.search(/\bDATA\s*;/);
  if (dataStart < 0) throw new Error('no DATA section');
  const afterData = text.indexOf(';', dataStart) + 1;
  const endIso = text.lastIndexOf('END-ISO-10303-21');
  let body = text.slice(afterData, endIso > 0 ? endIso : text.length);
  const endsec = body.lastIndexOf('ENDSEC');
  if (endsec >= 0) body = body.slice(0, endsec);

  const raw = splitStatements(body);
  // Compact ids to 1..N so the offset arithmetic is simple.
  const idMap = new Map<number, number>();
  const parsed: { id: number; rhs: string }[] = [];
  for (const s of raw) {
    const m = /^#(\d+)\s*=\s*/.exec(s);
    if (!m) continue;
    const id = Number(m[1]);
    idMap.set(id, idMap.size + 1);
    parsed.push({ id, rhs: s.slice(m[0].length) });
  }
  const statements: string[] = [];
  const types = new Map<number, string>();
  const refs = new Map<number, number[]>();
  for (const { id, rhs } of parsed) {
    const nid = idMap.get(id)!;
    const mapped = mapRefs(rhs, (r) => idMap.get(r) ?? 0);
    statements.push(mapped);
    const tm = /^([A-Z_][A-Z0-9_]*)\s*\(/i.exec(mapped);
    if (tm) types.set(nid, tm[1].toUpperCase());
    refs.set(nid, refsOf(mapped));
  }
  const pds: number[] = [];
  const related = new Set<number>();
  const pdShape = new Map<number, number>(); // PRODUCT_DEFINITION_SHAPE -> PD
  const sdr: [number, number][] = []; // (pds, rep)
  for (const [id, type] of types) {
    const r = refs.get(id) || [];
    if (type === 'PRODUCT_DEFINITION' || type === 'PRODUCT_DEFINITION_WITH_ASSOCIATED_DOCUMENTS') pds.push(id);
    else if (type === 'NEXT_ASSEMBLY_USAGE_OCCURRENCE' && r.length >= 2) related.add(r[1]);
    else if (type === 'PRODUCT_DEFINITION_SHAPE' && r.length) pdShape.set(id, r[r.length - 1]);
    else if (type === 'SHAPE_DEFINITION_REPRESENTATION' && r.length >= 2) sdr.push([r[0], r[1]]);
  }
  const roots = pds.filter((p) => !related.has(p));
  for (const root of roots.length ? roots : pds) {
    for (const [shapeId, rep] of sdr) {
      if (pdShape.get(shapeId) === root) {
        return { statements, maxId: statements.length, rootProductDefinition: root, rootShapeRepresentation: rep };
      }
    }
  }
  throw new Error('no root product with a shape');
}

// --- writer ------------------------------------------------------------------

const num = (v: number) => {
  if (!Number.isFinite(v)) return '0.';
  const r = Math.round(v * 1e6) / 1e6;
  const s = String(r === 0 ? 0 : r).toUpperCase();
  if (s.includes('.')) return s;
  return s.includes('E') ? s.replace('E', '.E') : `${s}.`;
};

function str(s: string): string {
  const ascii = s.replace(/[^\x20-\x7e]/g, '_').replace(/\\/g, '\\\\');
  return `'${ascii.replace(/'/g, "''")}'`;
}

class Writer {
  chunks: string[] = [];
  next = 1;
  add(rhs: string): number {
    const id = this.next++;
    this.chunks.push(`#${id}=${rhs};\n`);
    return id;
  }
  reserve(count: number): number {
    const base = this.next - 1;
    this.next += count;
    return base;
  }
  raw(text: string) {
    this.chunks.push(text);
  }
}

function signedArea(loop: Vec2[]): number {
  let a = 0;
  for (let i = 0, j = loop.length - 1; i < loop.length; j = i++) a += (loop[j][0] - loop[i][0]) * (loop[j][1] + loop[i][1]);
  return a / 2;
}

/** Remove consecutive duplicate points and the closing duplicate. */
function cleanLoop(loop: Vec2[]): Vec2[] {
  const out: Vec2[] = [];
  for (const p of loop) {
    const q = out[out.length - 1];
    if (!q || Math.hypot(p[0] - q[0], p[1] - q[1]) > 1e-6) out.push(p);
  }
  while (out.length > 2 && Math.hypot(out[0][0] - out[out.length - 1][0], out[0][1] - out[out.length - 1][1]) <= 1e-6) out.pop();
  return out;
}

export interface StepExportOptions {
  name: string;
  board: StepBoard;
  instances: StepInstance[];
  parts: Map<string, ParsedStepPart>;
}

/** Build the STEP file as a list of string chunks (for a Blob). */
export function writeStep(opts: StepExportOptions): string[] {
  const w = new Writer();
  const date = new Date().toISOString().slice(0, 19);
  const header =
    'ISO-10303-21;\nHEADER;\n' +
    "FILE_DESCRIPTION(('KicTrace board export'),'2;1');\n" +
    `FILE_NAME(${str(opts.name + '.step')},'${date}',(''),(''),'KicTrace','KicTrace','');\n` +
    "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n";

  // Shared contexts.
  const appCtx = w.add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')");
  w.add(`APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#${appCtx})`);
  const prodCtx = w.add(`PRODUCT_CONTEXT('',#${appCtx},'mechanical')`);
  const pdCtx = w.add(`PRODUCT_DEFINITION_CONTEXT('part definition',#${appCtx},'design')`);
  const mm = w.add('(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))');
  const rad = w.add('(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))');
  const sr = w.add('(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())');
  const unc = w.add(`UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-06),#${mm},'distance_accuracy_value','')`);
  const ctx = w.add(
    `(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#${unc}))GLOBAL_UNIT_ASSIGNED_CONTEXT((#${mm},#${rad},#${sr}))REPRESENTATION_CONTEXT('',''))`,
  );

  const point = (p: Vec3) => w.add(`CARTESIAN_POINT('',(${num(p[0])},${num(p[1])},${num(p[2])}))`);
  const dir = (d: Vec3) => w.add(`DIRECTION('',(${num(d[0])},${num(d[1])},${num(d[2])}))`);
  const axis = (o: Vec3, z: Vec3, x: Vec3) => w.add(`AXIS2_PLACEMENT_3D('',#${point(o)},#${dir(z)},#${dir(x)})`);

  const product = (name: string) => {
    const p = w.add(`PRODUCT(${str(name)},${str(name)},'',(#${prodCtx}))`);
    w.add(`PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#${p}))`);
    const pdf = w.add(`PRODUCT_DEFINITION_FORMATION('','',#${p})`);
    const pd = w.add(`PRODUCT_DEFINITION('design','',#${pdf},#${pdCtx})`);
    const pds = w.add(`PRODUCT_DEFINITION_SHAPE('','',#${pd})`);
    return { pd, pds };
  };

  // Root assembly: its shape representation lists one placement per child.
  const root = product(opts.name);
  const rootAxis = axis([0, 0, 0], [0, 0, 1], [1, 0, 0]);
  const childPlacements: number[] = [];
  const rootRepIndex = w.chunks.length;
  w.raw(''); // placeholder for the root SHAPE_REPRESENTATION (needs all placements)
  const rootRep = w.reserve(1) + 1;
  w.add(`SHAPE_DEFINITION_REPRESENTATION(#${root.pds},#${rootRep})`);

  let occurrence = 0;
  const instanceOf = (childPd: number, childRep: number, name: string, o: Vec3, z: Vec3, x: Vec3) => {
    occurrence += 1;
    const from = axis([0, 0, 0], [0, 0, 1], [1, 0, 0]);
    const to = axis(o, z, x);
    childPlacements.push(to);
    const idt = w.add(`ITEM_DEFINED_TRANSFORMATION('','',#${from},#${to})`);
    const nauo = w.add(`NEXT_ASSEMBLY_USAGE_OCCURRENCE('${occurrence}',${str(name)},'',#${root.pd},#${childPd},$)`);
    const pds = w.add(`PRODUCT_DEFINITION_SHAPE('','',#${nauo})`);
    const rel = w.add(
      `(REPRESENTATION_RELATIONSHIP('','',#${childRep},#${rootRep})REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION(#${idt})SHAPE_REPRESENTATION_RELATIONSHIP())`,
    );
    w.add(`CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(#${rel},#${pds})`);
  };

  // --- board solid (faceted B-rep) ---------------------------------------
  const board = product('PCB');
  const t = opts.board.thickness;
  const faces: number[] = [];
  const plane = (o: Vec3, z: Vec3, x: Vec3) => w.add(`PLANE('',#${axis(o, z, x)})`);
  const polyLoop = (pts: Vec3[]) => w.add(`POLY_LOOP('',(${pts.map((p) => '#' + point(p)).join(',')}))`);
  const face = (outer: Vec3[], holes: Vec3[][], o: Vec3, z: Vec3, x: Vec3) => {
    const bounds = [w.add(`FACE_OUTER_BOUND('',#${polyLoop(outer)},.T.)`)];
    for (const h of holes) bounds.push(w.add(`FACE_BOUND('',#${polyLoop(h)},.T.)`));
    faces.push(w.add(`FACE_SURFACE('',(${bounds.map((b) => '#' + b).join(',')}),#${plane(o, z, x)},.T.)`));
  };
  // KiCad's STEP convention: board bottom at z = 0, top at z = thickness.
  const top = t;
  const bottom = 0;
  for (const o of opts.board.outers) {
    let outer = cleanLoop(o.loop);
    if (outer.length < 3) continue;
    if (signedArea(outer) < 0) outer = [...outer].reverse(); // CCW seen from +Z
    const holes = o.holes.map(cleanLoop).filter((h) => h.length >= 3).map((h) => (signedArea(h) > 0 ? [...h].reverse() : h)); // CW
    // Top (normal +Z): outer CCW, holes CW.
    face(
      outer.map(([x, y]) => [x, y, top] as Vec3),
      holes.map((h) => h.map(([x, y]) => [x, y, top] as Vec3)),
      [0, 0, top],
      [0, 0, 1],
      [1, 0, 0],
    );
    // Bottom (normal −Z): reversed orientation.
    face(
      [...outer].reverse().map(([x, y]) => [x, y, bottom] as Vec3),
      holes.map((h) => [...h].reverse().map(([x, y]) => [x, y, bottom] as Vec3)),
      [0, 0, bottom],
      [0, 0, -1],
      [1, 0, 0],
    );
    // Side walls: one quad per edge, outward normal (outer CCW → normal = (dy, −dx)).
    for (const loop of [outer, ...holes]) {
      for (let i = 0; i < loop.length; i++) {
        const a = loop[i];
        const b = loop[(i + 1) % loop.length];
        const dx = b[0] - a[0];
        const dy = b[1] - a[1];
        const len = Math.hypot(dx, dy);
        if (len < 1e-7) continue;
        const nrm: Vec3 = [dy / len, -dx / len, 0];
        face(
          [
            [a[0], a[1], bottom],
            [b[0], b[1], bottom],
            [b[0], b[1], top],
            [a[0], a[1], top],
          ],
          [],
          [a[0], a[1], bottom],
          nrm,
          [dx / len, dy / len, 0],
        );
      }
    }
  }
  const shell = w.add(`CLOSED_SHELL('',(${faces.map((f) => '#' + f).join(',')}))`);
  const brep = w.add(`FACETED_BREP('PCB',#${shell})`);
  const boardAxis = axis([0, 0, 0], [0, 0, 1], [1, 0, 0]);
  const boardRep = w.add(`FACETED_BREP_SHAPE_REPRESENTATION('PCB',(#${brep},#${boardAxis}),#${ctx})`);
  w.add(`SHAPE_DEFINITION_REPRESENTATION(#${board.pds},#${boardRep})`);
  // Board colour.
  const [r, g, b] = opts.board.color;
  const colour = w.add(`COLOUR_RGB('',${num(r)},${num(g)},${num(b)})`);
  const fac = w.add(`FILL_AREA_STYLE_COLOUR('',#${colour})`);
  const fas = w.add(`FILL_AREA_STYLE('',(#${fac}))`);
  const ssfa = w.add(`SURFACE_STYLE_FILL_AREA(#${fas})`);
  const sss = w.add(`SURFACE_SIDE_STYLE('',(#${ssfa}))`);
  const ssu = w.add(`SURFACE_STYLE_USAGE(.BOTH.,#${sss})`);
  const psa = w.add(`PRESENTATION_STYLE_ASSIGNMENT((#${ssu}))`);
  const styled = w.add(`STYLED_ITEM('color',(#${psa}),#${brep})`);
  w.add(`MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',(#${styled}),#${ctx})`);
  instanceOf(board.pd, boardRep, 'PCB', [0, 0, 0], [0, 0, 1], [1, 0, 0]);

  // --- embedded part files -------------------------------------------------
  const embedded = new Map<string, { pd: number; rep: number }>();
  for (const [key, part] of opts.parts) {
    const base = w.reserve(part.maxId);
    const lines: string[] = [];
    part.statements.forEach((rhs, i) => {
      lines.push(`#${base + i + 1}=${mapRefs(rhs, (id) => (id ? id + base : 0))};\n`);
    });
    w.raw(lines.join(''));
    embedded.set(key, { pd: part.rootProductDefinition + base, rep: part.rootShapeRepresentation + base });
  }
  for (const inst of opts.instances) {
    const part = embedded.get(inst.key);
    if (!part) continue;
    instanceOf(part.pd, part.rep, inst.ref, inst.origin, inst.zAxis, inst.xAxis);
  }

  w.chunks[rootRepIndex] = `#${rootRep}=SHAPE_REPRESENTATION(${str(opts.name)},(#${rootAxis}${childPlacements.map((p) => ',#' + p).join('')}),#${ctx});\n`;
  return [header, ...w.chunks, 'ENDSEC;\nEND-ISO-10303-21;\n'];
}
