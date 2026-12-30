import { Maximize } from 'lucide-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Box3, CanvasTexture, Color, CylinderGeometry, DirectionalLight, Group, HemisphereLight, Mesh, MeshStandardMaterial, PerspectiveCamera, Raycaster, Scene, SRGBColorSpace, Sprite, SpriteMaterial, Vector2, Vector3, WebGLRenderer, type Material, type Object3D } from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { Button, Notice } from '../ui/parts';
import { loadModel } from './load';
import { collectParts, type Part } from './parts';

const views: Record<string, [number, number, number]> = { Isometric: [1, 0.8, 1.2], Front: [0, 0, 1], Right: [1, 0, 0], Top: [0, 1, 0.001], Bottom: [0, -1, 0.001] };

interface Paint { mesh: Mesh; original: Material | Material[]; part?: string }
interface Stage { model: Object3D; paints: Paint[]; pins: Group; render: () => void; look: (from: [number, number, number]) => void }
/** A place on the model to point at, in the model's own coordinates, with the direction it is reached from. */
export interface Pin { id: string; text: string; at: [number, number, number]; from: 1 | -1; colour: string }

/** A probe that stands on the board with a numbered head, always readable. */
function toProbe(pin: Pin, size: number, chosen: boolean) {
  const probe = new Group();
  const material = new MeshStandardMaterial({ color: pin.colour, emissive: pin.colour, emissiveIntensity: 0.55, roughness: 0.4 });
  const height = size * (chosen ? 2.6 : 1.8);
  const needle = new Mesh(new CylinderGeometry(size * 0.16, size * 0.03, height, 12), material);
  needle.position.y = height / 2;
  if (pin.from < 0) needle.rotation.x = Math.PI;
  needle.position.y *= pin.from;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 128;
  const c = canvas.getContext('2d')!;
  c.fillStyle = pin.colour;
  c.beginPath(); c.arc(64, 64, 58, 0, Math.PI * 2); c.fill();
  if (chosen) { c.lineWidth = 10; c.strokeStyle = '#ffffff'; c.stroke(); }
  c.fillStyle = '#ffffff';
  c.font = `600 ${pin.text.length > 2 ? 48 : 68}px "IBM Plex Sans", sans-serif`;
  c.textAlign = 'center';
  c.textBaseline = 'middle';
  c.fillText(pin.text, 64, 69);
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  const head = new Sprite(new SpriteMaterial({ map: texture, alphaTest: 0.5 }));
  head.scale.setScalar(size * (chosen ? 1.7 : 1.15));
  head.position.y = height * pin.from;
  probe.add(needle, head);
  probe.position.set(...pin.at);
  probe.userData.pin = pin.id;
  return probe;
}

/**
 * A 3D model to turn, zoom and click. `tint` gives a part a colour of its own (a CSS colour); it also holds for everything
 * inside the part. `side` turns the model over when it changes.
 */
export function ModelView({ url, format, label, onParts, onPick, selected, tint, hidden, pins, selectedPin, side, onPickPin, children }: {
  url: string; format: string; label: string; onParts?: (parts: Part[]) => void; onPick?: (path: string | undefined) => void;
  selected?: string; tint?: Map<string, string>; hidden?: Set<string>;
  pins?: Pin[]; selectedPin?: string; side?: 'top' | 'bottom'; onPickPin?: (id: string) => void; children?: ReactNode;
}) {
  const holder = useRef<HTMLDivElement>(null);
  const [stage, setStage] = useState<Stage>();
  const [problem, setProblem] = useState<string>();
  const handlers = useRef({ onParts, onPick, onPickPin });
  useEffect(() => { handlers.current = { onParts, onPick, onPickPin }; });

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
    lamp.position.set(0.5, 0.8, 1);
    lamp.target.position.set(0, 0, -1);   // a lamp on the viewer's head, so that every side is lit
    camera.add(lamp, lamp.target);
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
    const pins = new Group();
    scene.add(pins);
    const down = new Vector2();
    const position = (e: PointerEvent) => new Vector2(e.offsetX, e.offsetY);
    renderer.domElement.addEventListener('pointerdown', (e) => down.copy(position(e)));
    renderer.domElement.addEventListener('pointerup', (e) => {
      if (!model || e.button !== 0 || down.distanceTo(position(e)) > 4) return;   // turned, not clicked
      const at = new Vector2((e.offsetX / element.clientWidth) * 2 - 1, 1 - (e.offsetY / element.clientHeight) * 2);
      const ray = new Raycaster();
      ray.setFromCamera(at, camera);
      let pin: Object3D | null = ray.intersectObject(pins, true)[0]?.object ?? null;
      while (pin && !pin.userData.pin) pin = pin.parent;
      if (pin) { handlers.current.onPickPin?.(pin.userData.pin as string); return; }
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
      setStage({ model: loaded, paints, pins, render, look });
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

  useEffect(() => {
    if (!stage || !pins) return;
    const size = new Box3().setFromObject(stage.model).getSize(new Vector3()).length() / 22;
    stage.pins.add(...pins.map((p) => toProbe(p, size, p.id === selectedPin)));
    stage.render();
    return () => {
      stage.pins.traverse((o) => {
        if (o instanceof Mesh) { (o as Mesh).geometry.dispose(); ((o as Mesh).material as Material).dispose(); }
        if (o instanceof Sprite) { o.material.map?.dispose(); o.material.dispose(); }
      });
      stage.pins.clear();
    };
  }, [stage, pins, selectedPin]);

  useEffect(() => { if (stage && side) stage.look([0.35, side === 'top' ? 1 : -1, 0.75]); }, [stage, side]);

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
