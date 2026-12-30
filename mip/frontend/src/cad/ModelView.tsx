import { Maximize } from 'lucide-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Box3, Color, DirectionalLight, HemisphereLight, Mesh, MeshStandardMaterial, PerspectiveCamera, Raycaster, Scene, Vector2, Vector3, WebGLRenderer, type Material, type Object3D } from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { Button, Notice } from '../ui/parts';
import { loadModel } from './load';
import { collectParts, type Part } from './parts';

const views: Record<string, [number, number, number]> = { Isometric: [1, 0.8, 1.2], Front: [0, 0, 1], Right: [1, 0, 0], Top: [0, 1, 0.001] };

interface Paint { mesh: Mesh; original: Material | Material[]; part?: string }
interface Stage { model: Object3D; paints: Paint[]; render: () => void; look: (from: [number, number, number]) => void }

/**
 * A 3D model to turn, zoom and click. `tint` gives a part a colour of its own (a CSS colour); it also holds for everything
 * inside the part.
 */
export function ModelView({ url, format, label, onParts, onPick, selected, tint, hidden, children }: {
  url: string; format: string; label: string; onParts?: (parts: Part[]) => void; onPick?: (path: string | undefined) => void;
  selected?: string; tint?: Map<string, string>; hidden?: Set<string>; children?: ReactNode;
}) {
  const holder = useRef<HTMLDivElement>(null);
  const [stage, setStage] = useState<Stage>();
  const [problem, setProblem] = useState<string>();
  const handlers = useRef({ onParts, onPick });
  useEffect(() => { handlers.current = { onParts, onPick }; });

  useEffect(() => {
    const element = holder.current!;
    const abort = new AbortController();
    let renderer: WebGLRenderer;
    setStage(undefined);
    setProblem(undefined);
    try { renderer = new WebGLRenderer({ antialias: true, alpha: true }); } catch { setProblem('This browser cannot show 3D models: WebGL is not available.'); return; }
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.domElement.className = 'block touch-none';
    element.append(renderer.domElement);
    const scene = new Scene();
    const camera = new PerspectiveCamera(35, 1, 0.1, 1000);
    const lamp = new DirectionalLight(0xffffff, 2);
    lamp.position.set(0.5, 1, 0.8);
    camera.add(lamp);
    scene.add(camera, new HemisphereLight(0xffffff, 0x8a929a, 1.8));
    const controls = new OrbitControls(camera, renderer.domElement);
    // Nothing moves by itself, so a frame is drawn only when something changed.
    let queued = 0;
    const render = () => { queued ||= requestAnimationFrame(() => { queued = 0; renderer.render(scene, camera); }); };
    controls.addEventListener('change', render);
    const resize = new ResizeObserver(() => {
      const { clientWidth: w, clientHeight: h } = element;
      if (!w || !h) return;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      render();
    });
    resize.observe(element);

    let model: Object3D | undefined;
    const down = new Vector2();
    const position = (e: PointerEvent) => new Vector2(e.offsetX, e.offsetY);
    renderer.domElement.addEventListener('pointerdown', (e) => down.copy(position(e)));
    renderer.domElement.addEventListener('pointerup', (e) => {
      if (!model || e.button !== 0 || down.distanceTo(position(e)) > 4) return;   // turned, not clicked
      const at = new Vector2((e.offsetX / element.clientWidth) * 2 - 1, 1 - (e.offsetY / element.clientHeight) * 2);
      const ray = new Raycaster();
      ray.setFromCamera(at, camera);
      const visible = (o: Object3D | null): boolean => !o || (o.visible && visible(o.parent));
      let hit: Object3D | null = ray.intersectObject(model, true).find((h) => h.object instanceof Mesh && visible(h.object))?.object ?? null;
      while (hit && !hit.userData.part) hit = hit.parent;
      handlers.current.onPick?.(hit?.userData.part as string | undefined);
    });

    loadModel(url, format, abort.signal).then((loaded) => {
      if (abort.signal.aborted) return;
      const box = new Box3().setFromObject(loaded);
      if (box.isEmpty()) { setProblem('The file has no 3D shape to show.'); return; }
      const radius = box.getSize(new Vector3()).length() / 2;
      const center = box.getCenter(new Vector3());
      camera.near = radius / 100;
      camera.far = radius * 100;
      controls.minDistance = radius / 50;
      controls.maxDistance = radius * 20;
      const look = (from: [number, number, number]) => {
        const distance = (radius / Math.sin((camera.fov / 2) * (Math.PI / 180))) * Math.max(0.85, 0.92 / camera.aspect);
        controls.target.copy(center);
        camera.position.copy(center).addScaledVector(new Vector3(...from).normalize(), distance);
        camera.updateProjectionMatrix();
        controls.update();
        render();
      };
      model = loaded;
      scene.add(loaded);
      const parts = collectParts(loaded);
      const paints: Paint[] = [];
      loaded.traverse((o) => {
        if (!(o instanceof Mesh)) return;
        let owner: Object3D | null = o;
        while (owner && !owner.userData.part) owner = owner.parent;
        const mesh = o as Mesh;
        paints.push({ mesh, original: mesh.material, part: owner?.userData.part as string | undefined });
      });
      look(views.Isometric!);
      handlers.current.onParts?.(parts);
      setStage({ model: loaded, paints, render, look });
    }).catch((e: unknown) => { if (!abort.signal.aborted) setProblem(e instanceof Error ? e.message : 'The model could not be read.'); });

    return () => {
      abort.abort();
      cancelAnimationFrame(queued);
      resize.disconnect();
      controls.dispose();
      model?.traverse((o) => { if (o instanceof Mesh) { (o as Mesh).geometry.dispose(); [(o as Mesh).material].flat().forEach((m) => m.dispose()); } });
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [url, format]);

  useEffect(() => {
    if (!stage) return;
    const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
    const within = (part: string | undefined, of: string) => part !== undefined && (part === of || part.startsWith(`${of}/`));
    const made: Material[] = [];
    for (const { mesh, original, part } of stage.paints) {
      const colour = tint && [...tint].filter(([p]) => within(part, p)).sort(([a], [b]) => b.length - a.length)[0]?.[1];
      const picked = selected !== undefined && within(part, selected);
      if (colour || picked) {
        const first = [original].flat()[0] as MeshStandardMaterial;
        const material = new MeshStandardMaterial({ color: colour ? new Color(colour) : first.color, roughness: 0.65, vertexColors: !colour && first.vertexColors });
        if (picked) { material.emissive = new Color(accent); material.emissiveIntensity = 0.45; }
        made.push(material);
        mesh.material = material;
      } else mesh.material = original;
      mesh.visible = !(hidden && part && [...hidden].some((h) => within(part, h)));
    }
    stage.render();
    return () => { for (const { mesh, original } of stage.paints) mesh.material = original; made.forEach((m) => m.dispose()); };
  }, [stage, selected, tint, hidden]);

  return (
    <div className="flex h-full min-h-80 flex-col">
      <div className="flex flex-wrap items-center gap-1 border-b border-line px-2 py-1.5">
        {Object.entries(views).map(([name, from]) => <Button key={name} variant="quiet" disabled={!stage} onClick={() => stage!.look(from)}>{name === 'Isometric' && <Maximize size={14} aria-hidden />}{name === 'Isometric' ? 'Fit' : name}</Button>)}
        {children}
      </div>
      <div className="relative min-h-0 flex-1">
        <div ref={holder} role="img" aria-label={label} data-ready={!!stage} className="absolute inset-0 cursor-grab active:cursor-grabbing" />
        {problem ? <div className="absolute inset-x-4 top-4"><Notice tone="error">{problem}</Notice></div> : !stage && <p role="status" className="absolute inset-0 grid place-items-center text-muted">Reading the model…</p>}
      </div>
    </div>
  );
}
