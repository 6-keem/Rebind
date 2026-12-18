//! Rebind's PDF character layer: the per-character loops of `rebind/pdftext.py` and `rebind/extract.py`.
//!
//! pdfium is the library pypdfium2 has loaded: Python passes the addresses of the functions used here
//! (see `pdftext.NATIVE`), so both sides read the same pages through the same build of pdfium.
//! Every step mirrors the Python it replaced, down to float widths and the order of min/max, so the
//! extractors see exactly the same blocks.

use std::collections::HashMap;
use std::ffi::c_void;
use std::rc::Rc;

use pyo3::exceptions::PyKeyError;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyString, PyTuple};

// MuPDF's grouping thresholds, in units of the font size
const PARAGRAPH_DIST: f64 = 1.5;
const SPACE_DIST: f64 = 0.15;
const SPACE_MAX_DIST: f64 = 0.8;
const BASE_MAX_DIST: f64 = 0.8;
const FAKE_BOLD_MAX_DIST: f64 = 0.1;
const SUPERSCRIPT: i64 = 1;

type P = *mut c_void;

#[repr(C)]
#[derive(Default, Clone, Copy)]
struct Matrix {
    a: f32,
    b: f32,
    c: f32,
    d: f32,
    e: f32,
    f: f32,
}

#[repr(C)]
#[derive(Default, Clone, Copy)]
struct RectF {
    left: f32,
    top: f32,
    right: f32,
    bottom: f32,
}

/// The pdfium functions used here.
#[pyclass(frozen)]
#[derive(Clone, Copy)]
struct Api {
    count_chars: unsafe extern "C" fn(P) -> i32,
    unicode: unsafe extern "C" fn(P, i32) -> u32,
    text_object: unsafe extern "C" fn(P, i32) -> P,
    origin: unsafe extern "C" fn(P, i32, *mut f64, *mut f64) -> i32,
    loose: unsafe extern "C" fn(P, i32, *mut RectF) -> i32,
    char_matrix: unsafe extern "C" fn(P, i32, *mut Matrix) -> i32,
    char_box: unsafe extern "C" fn(P, i32, *mut f64, *mut f64, *mut f64, *mut f64) -> i32,
    obj_font: unsafe extern "C" fn(P) -> P,
    obj_size: unsafe extern "C" fn(P, *mut f32) -> i32,
    obj_mode: unsafe extern "C" fn(P) -> i32,
    obj_fill: unsafe extern "C" fn(P, *mut u32, *mut u32, *mut u32, *mut u32) -> i32,
    obj_stroke: unsafe extern "C" fn(P, *mut u32, *mut u32, *mut u32, *mut u32) -> i32,
    obj_bounds: unsafe extern "C" fn(P, *mut f32, *mut f32, *mut f32, *mut f32) -> i32,
    obj_matrix: unsafe extern "C" fn(P, *mut Matrix) -> i32,
}

#[pymethods]
impl Api {
    /// `fns`: function name -> address, for every pdfium function above.
    #[new]
    fn new(fns: HashMap<String, usize>) -> PyResult<Self> {
        let get = |name: &str| -> PyResult<usize> {
            match fns.get(name) {
                Some(&a) if a != 0 => Ok(a),
                _ => Err(PyKeyError::new_err(name.to_string())),
            }
        };
        // SAFETY: each address is the pdfium function of that name, whose C signature the field declares
        unsafe {
            Ok(Api {
                count_chars: std::mem::transmute::<usize, _>(get("FPDFText_CountChars")?),
                unicode: std::mem::transmute::<usize, _>(get("FPDFText_GetUnicode")?),
                text_object: std::mem::transmute::<usize, _>(get("FPDFText_GetTextObject")?),
                origin: std::mem::transmute::<usize, _>(get("FPDFText_GetCharOrigin")?),
                loose: std::mem::transmute::<usize, _>(get("FPDFText_GetLooseCharBox")?),
                char_matrix: std::mem::transmute::<usize, _>(get("FPDFText_GetMatrix")?),
                char_box: std::mem::transmute::<usize, _>(get("FPDFText_GetCharBox")?),
                obj_font: std::mem::transmute::<usize, _>(get("FPDFTextObj_GetFont")?),
                obj_size: std::mem::transmute::<usize, _>(get("FPDFTextObj_GetFontSize")?),
                obj_mode: std::mem::transmute::<usize, _>(get("FPDFTextObj_GetTextRenderMode")?),
                obj_fill: std::mem::transmute::<usize, _>(get("FPDFPageObj_GetFillColor")?),
                obj_stroke: std::mem::transmute::<usize, _>(get("FPDFPageObj_GetStrokeColor")?),
                obj_bounds: std::mem::transmute::<usize, _>(get("FPDFPageObj_GetBounds")?),
                obj_matrix: std::mem::transmute::<usize, _>(get("FPDFPageObj_GetMatrix")?),
            })
        }
    }
}

/// Python's min() and max() of two floats: the first one wins a tie.
#[inline]
fn pmin(a: f64, b: f64) -> f64 {
    if b < a { b } else { a }
}

#[inline]
fn pmax(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

/// A float as the key part Python's tuple equality would give (0.0 == -0.0).
#[inline]
fn key(x: f64) -> u64 {
    (x + 0.0).to_bits()
}

fn is_bullet(c: u32) -> bool {
    // MuPDF's plausible_bullet(): a line starting with one of these is not a text-indent paragraph
    const B: &[u32] = &[
        0x2a, 0xb7, 0x2022, 0x2023, 0x2043, 0x204c, 0x204d, 0x2219, 0x25c9, 0x25cb, 0x25cf, 0x25d8, 0x25e6,
        0x2619, 0x261a, 0x261b, 0x261c, 0x261d, 0x261e, 0x261f, 0x2765, 0x2767, 0x29be, 0x29bf, 0x2660,
        0x2661, 0x2662, 0x2663, 0x2664, 0x2665, 0x2666, 0x2667, 0xfffd,
    ];
    B.contains(&c)
        || (0x30..=0x39).contains(&c)
        || (0x1F446..=0x1F449).contains(&c)
        || (0x1F597..=0x1F5A3).contains(&c)
        || (0x1FBC1..=0x1FBC3).contains(&c)
}

/// What a text object's characters share (`obj_info` in the Python).
struct Style {
    name: Py<PyAny>,
    name_s: String,
    flags: i64,
    asc: Py<PyAny>, // the font's ascender and descender as reported (span "ascender"/"descender")
    desc: Py<PyAny>,
    size: f64,
    ndx: f64,
    ndy: f64,
    av: (f64, f64),
    dv: (f64, f64),
    argb: u32,
    mode: i32,
    skew: f64,
}

struct Font {
    name: Py<PyAny>,
    name_s: String,
    flags: i64,
    asc: Option<f64>,
    desc: Option<f64>,
}

/// A character as `_chars` produced it.
struct Ch {
    c: u32,
    px: f64,
    py: f64,
    q: Option<(f64, f64)>,
    st: Rc<Style>,
    index: i64,
    loose: (f64, f64, f64, f64),
    piece: bool,
}

/// A character placed on a line.
struct LCh {
    c: u32,
    px: f64,
    py: f64,
    qx: f64,
    qy: f64,
    synth: bool,
    st: Rc<Style>,
}

enum Block {
    Image(Py<PyAny>, Py<PyAny>), // bbox, object
    Text(Vec<(f64, f64, Vec<LCh>)>),
}

/// Per-document state: fonts and text object styles already seen, and character strings.
#[pyclass(unsendable)]
struct TextLayer {
    api: Api,
    fonts: Option<Py<PyAny>>, // the Python Fonts (address -> (name, flags, ascender, descender)), during blocks()
    category: Py<PyAny>,      // unicodedata.category
    font_cache: HashMap<usize, Font>,
    styles: HashMap<(usize, u64, [u64; 4], i32, u32), Rc<Style>>,
    strs: HashMap<u32, Py<PyAny>>,
    marks: HashMap<u32, bool>,
}

impl TextLayer {
    fn font(&mut self, py: Python<'_>, f: usize) -> PyResult<&mut Font> {
        if !self.font_cache.contains_key(&f) {
            let t = self.fonts.as_ref().unwrap().bind(py).call1((f,))?;
            let t = t.cast::<PyTuple>()?;
            let name = t.get_item(0)?;
            let font = Font {
                name_s: name.extract::<String>()?,
                name: name.unbind(),
                flags: t.get_item(1)?.extract()?,
                asc: t.get_item(2)?.extract()?,
                desc: t.get_item(3)?.extract()?,
            };
            self.font_cache.insert(f, font);
        }
        Ok(self.font_cache.get_mut(&f).unwrap())
    }

    fn string<'py>(&mut self, py: Python<'py>, c: u32) -> PyResult<Bound<'py, PyAny>> {
        if let Some(s) = self.strs.get(&c) {
            return Ok(s.bind(py).clone());
        }
        let s = match char::from_u32(c) {
            Some(ch) => PyString::new(py, ch.encode_utf8(&mut [0; 4])).into_any(),
            None => py.import("builtins")?.getattr("chr")?.call1((c,))?, // a lone surrogate
        };
        self.strs.insert(c, s.clone().unbind());
        Ok(s)
    }

    fn is_mark(&mut self, py: Python<'_>, c: u32) -> PyResult<bool> {
        if c < 0x300 {
            return Ok(false);
        }
        if let Some(&m) = self.marks.get(&c) {
            return Ok(m);
        }
        let s = self.string(py, c)?.unbind();
        let m = self.category.bind(py).call1((s,))?.extract::<String>()? == "Mn";
        self.marks.insert(c, m);
        Ok(m)
    }

    /// `_chars`: the page's characters in content-stream order.
    fn chars(&mut self, py: Python<'_>, tp: P, objs: &[(usize, i32)], bx: (f64, f64, f64, f64)) -> PyResult<Vec<Ch>> {
        let api = self.api;
        let (l, t, _, _) = bx;
        let index: HashMap<usize, i64> = objs
            .iter()
            .enumerate()
            .filter(|(_, (_, ty))| *ty == 1)
            .map(|(k, (o, _))| (*o, k as i64))
            .collect();
        let mut per_obj: HashMap<usize, Rc<Style>> = HashMap::new();
        // pdfium writes into these; a failed call leaves the previous values, as the ctypes ones did
        let mut m = Matrix::default();
        let mut rf = RectF::default();
        let (mut x, mut y) = (0f64, 0f64);
        let mut fs = 0f32;
        let (mut r, mut g, mut b, mut a) = (0u32, 0u32, 0u32, 0u32);

        // per text object: font, size, direction and the a/d vectors
        macro_rules! obj_info {
            ($o:expr, $mat:expr, $i:expr) => {{
                let o: P = $o as P;
                let (ma, mb, mc, md): (f64, f64, f64, f64) = $mat;
                let f = unsafe { (api.obj_font)(o) } as usize;
                unsafe { (api.obj_size)(o, &mut fs) };
                let mode = unsafe { (api.obj_mode)(o) };
                unsafe {
                    if mode == 1 || mode == 5 {
                        (api.obj_stroke)(o, &mut r, &mut g, &mut b, &mut a); // stroked text
                    } else {
                        (api.obj_fill)(o, &mut r, &mut g, &mut b, &mut a);
                    }
                }
                let argb = if mode == 3 || mode == 7 { 0 } else { (a << 24) | (r << 16) | (g << 8) | b }; // 3, 7: invisible
                let k = (f, key(fs as f64), [key(ma), key(mb), key(mc), key(md)], mode, argb);
                match self.styles.get(&k) {
                    Some(st) => st.clone(),
                    None => {
                        let s = fs as f64;
                        let i: Option<i32> = $i;
                        let font = self.font(py, f)?;
                        if font.asc.is_none() {
                            // a Type3 font: pdfium's loose box spans the FontBBox vertically (unrotated text only)
                            let (mut asc, mut desc) = (0.8, -0.2);
                            if let Some(i) = i {
                                if mb == 0.0 && md != 0.0 && s != 0.0 {
                                    unsafe { (api.origin)(tp, i, &mut x, &mut y) };
                                    asc = (rf.top as f64 - y) / (s * md);
                                    desc = (rf.bottom as f64 - y) / (s * md);
                                }
                            }
                            font.asc = Some(asc);
                            font.desc = Some(desc);
                        }
                        let size = (s * (ma * md - mb * mc).abs().sqrt()) as f32 as f64; // MuPDF works in floats
                        let dl = ma.hypot(mb);
                        let dl = if dl == 0.0 { 1.0 } else { dl };
                        let (ndx, ndy) = (ma / dl, -mb / dl);
                        let (fasc, fdesc) = (font.asc.unwrap(), font.desc.unwrap());
                        let (mut asc, mut desc) = (fasc, fdesc);
                        if asc - desc < 1.0 {
                            // PyMuPDF stretches too-small boxes to the font size (JM_char_quad)
                            let h = asc - desc;
                            asc = asc / h;
                            desc = desc / h;
                        }
                        let st = Rc::new(Style {
                            name: font.name.clone_ref(py),
                            name_s: font.name_s.clone(),
                            flags: font.flags,
                            asc: fasc.into_pyobject(py)?.into_any().unbind(),
                            desc: fdesc.into_pyobject(py)?.into_any().unbind(),
                            size,
                            ndx,
                            ndy,
                            av: (mc * asc * s, -md * asc * s),
                            dv: (mc * desc * s, -md * desc * s),
                            argb,
                            mode,
                            skew: if md != 0.0 { (mc / md).abs() } else { 0.0 },
                        });
                        self.styles.insert(k, st.clone());
                        st
                    }
                }
            }};
        }

        let mut out: Vec<Ch> = Vec::new();
        let n = unsafe { (api.count_chars)(tp) };
        for i in 0..n {
            unsafe { (api.loose)(tp, i, &mut rf) };
            if rf.left == rf.right && rf.top == rf.bottom {
                continue; // generated by pdfium (a space or line break it inferred)
            }
            let mut u = unsafe { (api.unicode)(tp, i) };
            if u == 2 {
                u = 0x2D; // pdfium marks a hyphen at the end of a line with 0x02
            } else if u == 0 || u == 0xFFFE {
                continue;
            }
            let k = unsafe { (api.text_object)(tp, i) } as usize;
            let st = match per_obj.get(&k) {
                Some(st) => st.clone(),
                None => {
                    unsafe { (api.char_matrix)(tp, i, &mut m) };
                    let st = obj_info!(k, (m.a as f64, m.b as f64, m.c as f64, m.d as f64), Some(i));
                    per_obj.insert(k, st.clone());
                    st
                }
            };
            unsafe { (api.origin)(tp, i, &mut x, &mut y) };
            let (px, py_) = (x - l, t - y);
            let loose = (rf.left as f64, rf.top as f64, rf.right as f64, rf.bottom as f64);
            let adv = if st.ndy == 0.0 {
                loose.2 - loose.0 - st.skew * (loose.1 - loose.3)
            } else {
                ((loose.2 - loose.0) * st.ndx).abs() + ((loose.1 - loose.3) * st.ndy).abs()
            };
            // one glyph that maps to several characters (a ligature): pdfium repeats the glyph's
            // position, MuPDF adds the extra characters with no width
            let piece = match out.last() {
                Some(p) => p.loose == loose && p.px == px && p.py == py_,
                None => false,
            };
            out.push(Ch {
                c: u,
                px,
                py: py_,
                q: Some((px + adv * st.ndx, py_ + adv * st.ndy)),
                st,
                index: *index.get(&k).unwrap_or(&-1),
                loose,
                piece,
            });
        }
        // pdfium leaves out text objects whose glyphs have no extent (a lone space or no-break space):
        // put a space at their origin, MuPDF keeps them
        let (mut bl, mut bb, mut br, mut bt) = (0f32, 0f32, 0f32, 0f32);
        for (k, (o, ty)) in objs.iter().enumerate() {
            if *ty != 1 || per_obj.contains_key(o) {
                continue;
            }
            unsafe { (api.obj_bounds)(*o as P, &mut bl, &mut bb, &mut br, &mut bt) };
            if br as f64 - bl as f64 > 0.01 {
                continue; // dropped for another reason (drawn twice for a bold effect)
            }
            unsafe { (api.obj_matrix)(*o as P, &mut m) };
            let st = obj_info!(*o, (m.a as f64, m.b as f64, m.c as f64, m.d as f64), None);
            out.push(Ch {
                c: 0x20,
                px: m.e as f64 - l,
                py: t - m.f as f64,
                q: None,
                st,
                index: k as i64,
                loose: (f64::NAN, 0.0, 0.0, 0.0),
                piece: false,
            });
        }
        out.sort_by_key(|ch| ch.index); // stable: keeps pdfium's order inside each object
        fix_spaces(&mut out);
        Ok(out)
    }
}

/// `_fix_spaces`: give the spaces put in for dropped objects an advance.
fn fix_spaces(chars: &mut Vec<Ch>) {
    let mut i = 0;
    while i < chars.len() {
        if chars[i].q.is_none() {
            let ch = &chars[i];
            let size = ch.st.size;
            let same_line = i + 1 < chars.len() && {
                let nxt = &chars[i + 1];
                (nxt.py - ch.py).abs() < size * 0.1 && ch.st.ndy == 0.0 && nxt.st.ndy == 0.0
            };
            // the next character on the line shows the advance; a character drawn at (or before) the
            // same spot means the dropped one had none. At a line end there is nothing to measure:
            // after a dash or slash it is a break opportunity (U+200B), elsewhere a space.
            let gap = if same_line {
                chars[i + 1].px - ch.px
            } else if i > 0 && matches!(chars[i - 1].c, 0x2014 | 0x2013 | 0x2F) {
                0.0
            } else {
                size * 0.25
            };
            let adv = if gap > 0.0 { pmin(gap, size) } else { 0.0 };
            let q = (ch.px + adv * ch.st.ndx, ch.py);
            if adv < size * 0.05 {
                chars.remove(i); // a zero-width character (U+200B, U+2060)
                continue;
            }
            chars[i].q = Some(q);
        }
        i += 1;
    }
}

fn union(rects: impl Iterator<Item = (f64, f64, f64, f64)>) -> (f64, f64, f64, f64) {
    let (mut x0, mut y0, mut x1, mut y1) = (f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
    for r in rects {
        x0 = pmin(x0, r.0);
        y0 = pmin(y0, r.1);
        x1 = pmax(x1, r.2);
        y1 = pmax(y1, r.3);
    }
    (x0, y0, x1, y1)
}

#[pymethods]
impl TextLayer {
    #[new]
    fn new(api: PyRef<'_, Api>, category: Py<PyAny>) -> Self {
        TextLayer {
            api: *api,
            fonts: None,
            category,
            font_cache: HashMap::new(),
            styles: HashMap::new(),
            strs: HashMap::new(),
            marks: HashMap::new(),
        }
    }

    /// `text_blocks`: blocks > lines > spans > chars like PyMuPDF's rawdict. `objs`: (address, type) of
    /// every page object; `pics`: (object index, bbox, object) of the images. Image blocks carry "obj".
    fn blocks<'py>(
        &mut self,
        py: Python<'py>,
        fonts: Py<PyAny>,
        textpage: usize,
        objs: Vec<(usize, i32)>,
        bx: (f64, f64, f64, f64),
        pics: Vec<(i64, Py<PyAny>, Py<PyAny>)>,
    ) -> PyResult<Bound<'py, PyList>> {
        let (_, _, w, h) = bx;
        self.fonts = Some(fonts); // not kept: the Fonts object holds this one
        let chars = self.chars(py, textpage as P, &objs, bx);
        self.fonts = None;
        let chars = chars?;

        let mut blocks: Vec<Block> = Vec::new();
        // the current block is the last of `blocks` while `in_block`; the current line its last line
        let mut in_block = false;
        let mut in_line = false;
        let (mut pen, mut lag, mut start) = ((0.0, 0.0), (0.0, 0.0), (0.0, 0.0));
        let mut lastchar: u32 = 0x20;
        let mut maybe_bullet = false;
        let mut pics = pics.into_iter().peekable();

        for ch in chars {
            let (c, px, py_, size) = (ch.c, ch.px, ch.py, ch.st.size);
            let (qx, qy) = ch.q.unwrap();
            let (ndx, ndy) = (ch.st.ndx, ch.st.ndy);
            while pics.peek().is_some_and(|p| p.0 < ch.index) {
                let (_, r, o) = pics.next().unwrap();
                blocks.push(Block::Image(r, o));
                in_block = false;
                in_line = false;
            }
            // MuPDF's glyph clipping: drop characters entirely outside the page
            if pmax(px, qx) < 0.0 || pmin(px, qx) > w || py_ - size > h || py_ + size < 0.0 {
                continue;
            }
            if in_line && (ch.piece || self.is_mark(py, c)?) {
                if let Some(Block::Text(lines)) = blocks.last_mut() {
                    lines.last_mut().unwrap().2.push(LCh { c, px: pen.0, py: pen.1, qx: pen.0, qy: pen.1, synth: false, st: ch.st });
                }
                lastchar = c;
                continue;
            }
            let (mut new_para, mut new_line, mut add_space) = (true, true, false);
            if in_line {
                let (lx, ly) = match blocks.last() {
                    Some(Block::Text(lines)) => (lines.last().unwrap().0, lines.last().unwrap().1),
                    _ => unreachable!(),
                };
                if lx * ndx + ly * ndy >= 0.999 && size > 0.0 {
                    if (px - lag.0).hypot(py_ - lag.1) / size < FAKE_BOLD_MAX_DIST && c == lastchar {
                        continue; // the same glyph drawn again on top (fake bold)
                    }
                    let (ddx, ddy) = (px - pen.0, py_ - pen.1);
                    let spacing = (ndx * ddx + ndy * ddy) / size;
                    let base = (-ndy * ddx + ndx * ddy) / size;
                    new_para = false;
                    if base.abs() < BASE_MAX_DIST {
                        if spacing.abs() < SPACE_DIST || (-SPACE_MAX_DIST < spacing && spacing < 0.0) {
                            new_line = false;
                        } else if 0.0 < spacing && spacing < SPACE_MAX_DIST {
                            add_space = lastchar != 0x20 && (lastchar < 0x700 || (0x2000..=0x20CF).contains(&lastchar));
                            new_line = false;
                        }
                    } else if base.abs() <= PARAGRAPH_DIST {
                        if px - start.0 > 0.5 && !maybe_bullet {
                            new_para = true;
                        }
                    } else {
                        new_para = true;
                    }
                }
            }
            if new_para || !in_block {
                blocks.push(Block::Text(Vec::new()));
                in_block = true;
                in_line = false;
            }
            let Some(Block::Text(lines)) = blocks.last_mut() else { unreachable!() };
            if new_line || !in_line {
                lines.push((ndx, ndy, Vec::new()));
                in_line = true;
                start = (px, py_);
                maybe_bullet = is_bullet(c);
            }
            let line = &mut lines.last_mut().unwrap().2;
            if add_space && c != 0x20 {
                line.push(LCh { c: 0x20, px: pen.0, py: pen.1, qx: px, qy: py_, synth: true, st: ch.st.clone() });
            }
            line.push(LCh { c, px, py: py_, qx, qy, synth: false, st: ch.st });
            lastchar = c;
            lag = (px, py_);
            pen = (qx, qy);
        }
        for (_, r, o) in pics {
            blocks.push(Block::Image(r, o));
        }

        let out = PyList::empty(py);
        for blk in blocks {
            match blk {
                Block::Image(r, o) => {
                    let d = PyDict::new(py);
                    d.set_item(intern!(py, "type"), 1)?;
                    d.set_item(intern!(py, "bbox"), r)?;
                    d.set_item(intern!(py, "obj"), o)?;
                    out.append(d)?;
                }
                Block::Text(lines) => {
                    let pylines = PyList::empty(py);
                    let mut boxes = Vec::new();
                    for (ndx, ndy, lchars) in lines {
                        let (spans, bbox) = self.spans(py, &lchars, ndx, ndy, w, h)?;
                        if let Some(bbox) = bbox {
                            let d = PyDict::new(py);
                            d.set_item(intern!(py, "bbox"), bbox)?;
                            d.set_item(intern!(py, "wmode"), 0)?;
                            d.set_item(intern!(py, "dir"), (ndx, ndy))?;
                            d.set_item(intern!(py, "spans"), spans)?;
                            pylines.append(d)?;
                            boxes.push(bbox);
                        }
                    }
                    if !boxes.is_empty() {
                        let d = PyDict::new(py);
                        d.set_item(intern!(py, "type"), 0)?;
                        d.set_item(intern!(py, "bbox"), union(boxes.into_iter()))?;
                        d.set_item(intern!(py, "lines"), pylines)?;
                        out.append(d)?;
                    }
                }
            }
        }
        Ok(out)
    }
}

impl TextLayer {
    /// `_spans`: split a line into spans of one style (PyMuPDF's JM_make_spanlist). Returns the spans
    /// and the union of their boxes (None when the line has none).
    fn spans<'py>(
        &mut self,
        py: Python<'py>,
        chars: &[LCh],
        ndx: f64,
        ndy: f64,
        w: f64,
        h: f64,
    ) -> PyResult<(Bound<'py, PyList>, Option<(f64, f64, f64, f64)>)> {
        struct Span<'py> {
            st: Rc<Style>,
            flags: i64,
            origin: (f64, f64),
            bbox: (f64, f64, f64, f64),
            chars: Bound<'py, PyList>,
            text: String,
            pytext: Option<Vec<Bound<'py, PyAny>>>, // when a character is not valid UTF-8 (a lone surrogate)
        }
        let mut spans: Vec<Span> = Vec::new();
        let first_y = chars[0].py;
        let horizontal = ndx == 1.0 && ndy == 0.0;
        for ch in chars {
            let (px, py_, qx, qy) = (ch.px, ch.py, ch.qx, ch.qy);
            let (av, dv) = (ch.st.av, ch.st.dv);
            // the char's quad: origin and advance end, raised by the ascender and lowered by the descender
            let bbox = if av.0 == 0.0 && py_ == qy && px <= qx {
                (px, py_ + av.1, qx, py_ + dv.1)
            } else {
                let xs = [px + dv.0, px + av.0, qx + dv.0, qx + av.0];
                let ys = [py_ + dv.1, py_ + av.1, qy + dv.1, qy + av.1];
                (
                    xs[1..].iter().fold(xs[0], |m, &v| pmin(m, v)),
                    ys[1..].iter().fold(ys[0], |m, &v| pmin(m, v)),
                    xs[1..].iter().fold(xs[0], |m, &v| pmax(m, v)),
                    ys[1..].iter().fold(ys[0], |m, &v| pmax(m, v)),
                )
            };
            if bbox.2 < 0.0 || bbox.0 > w || bbox.3 < 0.0 || bbox.1 > h {
                continue;
            }
            let size = ch.st.size;
            let flags = ch.st.flags | if horizontal && py_ < first_y - size * 0.1 { SUPERSCRIPT } else { 0 };
            let same = spans.last().is_some_and(|s| {
                s.st.size == size && s.flags == flags && s.st.name_s == ch.st.name_s && s.st.argb == ch.st.argb
                    && s.st.mode == ch.st.mode
            });
            if !same {
                spans.push(Span {
                    st: ch.st.clone(),
                    flags,
                    origin: (px, py_),
                    bbox,
                    chars: PyList::empty(py),
                    text: String::new(),
                    pytext: None,
                });
            } else {
                let s = spans.last_mut().unwrap();
                let b = s.bbox;
                s.bbox = (pmin(b.0, bbox.0), pmin(b.1, bbox.1), pmax(b.2, bbox.2), pmax(b.3, bbox.3));
            }
            let s = spans.last_mut().unwrap();
            let cs = self.string(py, ch.c)?;
            let d = PyDict::new(py);
            d.set_item(intern!(py, "c"), &cs)?;
            d.set_item(intern!(py, "origin"), (px, py_))?;
            d.set_item(intern!(py, "bbox"), bbox)?;
            d.set_item(intern!(py, "synthetic"), ch.synth)?;
            s.chars.append(d)?;
            match char::from_u32(ch.c) {
                Some(c) if s.pytext.is_none() => s.text.push(c),
                _ => {
                    if s.pytext.is_none() {
                        let mut v = Vec::new();
                        for c in s.text.chars() {
                            v.push(self.string(py, c as u32)?);
                        }
                        s.pytext = Some(v);
                    }
                    s.pytext.as_mut().unwrap().push(cs);
                }
            }
        }
        let out = PyList::empty(py);
        let mut boxes = Vec::new();
        for s in spans {
            let d = PyDict::new(py);
            d.set_item(intern!(py, "size"), s.st.size)?;
            d.set_item(intern!(py, "flags"), s.flags)?;
            d.set_item(intern!(py, "font"), s.st.name.bind(py))?;
            d.set_item(intern!(py, "color"), s.st.argb & 0xFFFFFF)?;
            d.set_item(intern!(py, "ascender"), s.st.asc.bind(py))?;
            d.set_item(intern!(py, "descender"), s.st.desc.bind(py))?;
            d.set_item(intern!(py, "origin"), s.origin)?;
            d.set_item(intern!(py, "bbox"), s.bbox)?;
            d.set_item(intern!(py, "chars"), s.chars)?;
            match s.pytext {
                None => d.set_item(intern!(py, "text"), s.text)?,
                Some(parts) => d.set_item(intern!(py, "text"), PyString::new(py, "").call_method1("join", (parts,))?)?,
            }
            boxes.push(s.bbox);
            out.append(d)?;
        }
        let bbox = if boxes.is_empty() { None } else { Some(union(boxes.into_iter())) };
        Ok((out, bbox))
    }
}

/// Synthetic italics are drawn with a skewed text matrix; pdfium exposes it per char.
#[pyclass(frozen)]
struct ItalicIndex {
    grid: HashMap<i64, Vec<(f64, f64, f64)>>,
}

#[pymethods]
impl ItalicIndex {
    #[new]
    fn new(api: PyRef<'_, Api>, textpage: usize, height: f64) -> Self {
        let tp = textpage as P;
        let mut m = Matrix::default();
        let (mut l, mut r, mut b, mut t) = (0f64, 0f64, 0f64, 0f64);
        let mut grid: HashMap<i64, Vec<(f64, f64, f64)>> = HashMap::new();
        let n = unsafe { (api.count_chars)(tp) };
        for i in 0..n {
            unsafe { (api.char_matrix)(tp, i, &mut m) };
            if (m.c as f64).abs() > 0.05 {
                unsafe { (api.char_box)(tp, i, &mut l, &mut r, &mut b, &mut t) };
                let cy = height - (b + t) / 2.0;
                grid.entry((cy / 8.0).floor() as i64).or_default().push(((l + r) / 2.0, cy, pmax(1.5, (r - l) / 2.0)));
            }
        }
        ItalicIndex { grid }
    }

    fn __call__(&self, cx: f64, cy: f64) -> bool {
        let k = (cy / 8.0).floor() as i64;
        for k in [k - 1, k, k + 1] {
            if let Some(v) = self.grid.get(&k) {
                for &(x, y, hw) in v {
                    if (y - cy).abs() < 6.0 && (x - cx).abs() <= hw + 0.6 {
                        return true;
                    }
                }
            }
        }
        false
    }
}

/// The link under a point: the first of (x0, y0, x1, y1, target) whose rect, grown by 1, holds it.
#[pyclass(frozen)]
struct LinkIndex {
    links: Vec<(f64, f64, f64, f64, Py<PyAny>)>,
}

#[pymethods]
impl LinkIndex {
    #[new]
    fn new(links: Vec<(f64, f64, f64, f64, Py<PyAny>)>) -> Self {
        LinkIndex { links }
    }

    fn __call__(&self, py: Python<'_>, x: f64, y: f64) -> Option<Py<PyAny>> {
        self.links
            .iter()
            .find(|(x0, y0, x1, y1, _)| x0 - 1.0 <= x && x <= x1 + 1.0 && y0 - 1.0 <= y && y <= y1 + 1.0)
            .map(|l| l.4.clone_ref(py))
    }
}

#[pymodule]
fn rebind_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Api>()?;
    m.add_class::<TextLayer>()?;
    m.add_class::<ItalicIndex>()?;
    m.add_class::<LinkIndex>()?;
    Ok(())
}
