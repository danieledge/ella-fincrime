import './styles/index.css';

export { Glyph, type GlyphName } from './components/Glyph';
export { DispositionTag, dispositionLabel, DISPOSITION_ORDER, type Disposition } from './components/Disposition';
export { MachineInk, HumanInk, SourceInk, Notice } from './components/Ink';
export {
  EvidenceChip,
  chipLabel,
  chipName,
  type EvidenceMeta,
  type EvidenceKind,
  type EvidenceState,
} from './components/EvidenceChip';
export { StatusStrip, type StatusStripProps } from './components/StatusStrip';
export { ConfidenceBand, type Band } from './components/Confidence';
export { Overlay } from './components/Overlay';
export { TabSet, type TabDef } from './components/Tabs';
