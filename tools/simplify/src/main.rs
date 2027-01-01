//! Simpler shapes of a mesh for tools/make_animals.py: `simplify IN OUT`. Each level has at most so many triangles and is made
//! of the last one. All little endian, four bytes each.
//! IN: numbers of points, of values beside each, of corners, of levels, 1 to go across seams; then places, values, weights of
//! the values, corners, triangles wanted of each level. OUT: for each level the number of its corners, then them.

use meshopt::{SimplifyOptions, VertexDataAdapter};

fn bytes<T>(v: &[T]) -> &[u8] {
    // Plain numbers only.
    unsafe { std::slice::from_raw_parts(v.as_ptr().cast(), std::mem::size_of_val(v)) }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let (from, to) = (args.next().ok_or("simplify IN OUT")?, args.next().ok_or("simplify IN OUT")?);
    let data: Vec<u32> = std::fs::read(from)?.chunks_exact(4).map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]])).collect();
    let [points, values, corners, levels, seams] = [0, 1, 2, 3, 4].map(|i| data[i] as usize);
    let mut rest = &data[5..];
    let mut take = |n: usize| {
        let (a, b) = rest.split_at(n);
        rest = b;
        a.to_vec()
    };
    let floats = |v: Vec<u32>| v.into_iter().map(f32::from_bits).collect::<Vec<f32>>();
    let (places, beside, weights) = (floats(take(points * 3)), floats(take(points * values)), floats(take(values)));
    let (mut indices, goals) = (take(corners), take(levels));
    let at = VertexDataAdapter::new(bytes(&places), 12, 0)?;
    let size = meshopt::simplify_scale(&at);
    let free = vec![false; points];
    let how = if seams == 1 { SimplifyOptions::Prune | SimplifyOptions::Permissive } else { SimplifyOptions::None };
    let mut out: Vec<u32> = Vec::new();
    for goal in goals {
        let mut off = 0.0;
        indices = match values {
            0 => meshopt::simplify(&indices, &at, goal as usize * 3, 1.0, how, Some(&mut off)),
            _ => meshopt::simplify_with_attributes_and_locks(&indices, &at, &beside, &weights, values * 4, &free, goal as usize * 3, 1.0, how, Some(&mut off)),
        };
        println!("{} triangles, off by {:.1} mm", indices.len() / 3, off * size * 1e3);
        out.push(indices.len() as u32);
        out.extend_from_slice(&indices);
    }
    std::fs::write(to, bytes(&out))?;
    Ok(())
}
