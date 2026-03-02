export type DomainMode = 'auto' | 'academic' | 'fiction' | 'technical' | 'journalism' | 'general';

export interface TerminologyLock {
  term: string;
  translation: string;
  locked: boolean;
}

export interface CharacterRelation {
  character_a: string;
  character_b: string;
  relationship: string;
}

export interface TranslationRequest {
  text: string;
  source_language: string;
  target_language: string;
  mode: DomainMode;
  terminology_locks: TerminologyLock[];
  character_relations: CharacterRelation[];
  use_context_memory: boolean;
}

export interface TranslationResponse {
  detected_domain: string;
  applied_mode: string;
  translation: string;
  terminology_map: Record<string, string>;
  character_context: CharacterRelation[];
  comparison: {
    baseline_translation: string;
    linguamind_translation: string;
  };
}

export interface ExtractResponse {
  filename: string;
  text: string;
}

export interface DocumentTranslationResponse {
  document_id: string;
  filename: string;
  detected_domain: string;
  applied_mode: string;
  translated_text: string;
  available_exports: Array<'txt' | 'docx' | 'pdf'>;
}

// Novel translation
export interface NovelTranslateRequest {
  text: string;
  source_language: string;
  target_language: string;
  style: string;
  glossary: string[];
  context: string;
}

export interface NovelTranslateResponse {
  translation: string;
  provider: string;
}

// Convert / Edit
export interface ConvertRequest {
  text: string;
  genre: string;
  custom_instructions: string;
}

export interface ConvertChatRequest {
  original_text: string;
  previous_result: string;
  user_instruction: string;
  genre: string;
}

export interface ConvertResponse {
  result: string;
  provider: string;
}

// Studio Tài Liệu
export interface StudioChapterInfo {
  index: number;
  title: string;
  status: 'pending' | 'processing' | 'done';
  has_refined: boolean;
}

export interface StudioUploadResponse {
  session_id: string;
  filename: string;
  genre: string;
  chapters: StudioChapterInfo[];
}

export interface StudioSessionInfo {
  session_id: string;
  filename: string;
  genre: string;
  glossary: string[];
  chapters: StudioChapterInfo[];
}

export interface StudioChapterDetail {
  index: number;
  title: string;
  status: string;
  content: string;
  refined: string;
}

export interface StudioRefineResponse {
  refined: string;
  provider: string;
}

const API_BASE = 'http://localhost:8000/api';

export async function translate(payload: TranslationRequest): Promise<TranslationResponse> {
  const response = await fetch(`${API_BASE}/translate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw new Error('Translation request failed');
  }

  return response.json();
}

export async function extractTextFromFile(file: File): Promise<ExtractResponse> {
  const formData = new FormData();
  formData.append('file', file);

  const response = await fetch(`${API_BASE}/extract`, {
    method: 'POST',
    body: formData,
  });

  if (!response.ok) {
    throw new Error('File extraction failed');
  }

  return response.json();
}

export async function translateDocumentFile(params: {
  file: File;
  sourceLanguage: string;
  targetLanguage: string;
  mode: DomainMode;
}): Promise<DocumentTranslationResponse> {
  const formData = new FormData();
  formData.append('file', params.file);
  formData.append('source_language', params.sourceLanguage);
  formData.append('target_language', params.targetLanguage);
  formData.append('mode', params.mode);

  const response = await fetch(`${API_BASE}/document/translate`, {
    method: 'POST',
    body: formData,
  });

  if (!response.ok) {
    throw new Error('Document translation failed');
  }

  return response.json();
}

export async function translateNovel(payload: NovelTranslateRequest): Promise<NovelTranslateResponse> {
  const response = await fetch(`${API_BASE}/novel/translate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw new Error('Novel translation failed');
  }

  return response.json();
}

export async function convertText(payload: ConvertRequest): Promise<ConvertResponse> {
  const response = await fetch(`${API_BASE}/convert`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw new Error('Convert failed');
  }

  return response.json();
}

export async function convertChat(payload: ConvertChatRequest): Promise<ConvertResponse> {
  const response = await fetch(`${API_BASE}/convert/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw new Error('Convert chat failed');
  }

  return response.json();
}

export function getDocumentDownloadUrl(documentId: string, format: 'txt' | 'docx' | 'pdf'): string {
  return `${API_BASE}/document/${documentId}/download?export_format=${format}`;
}

export function getDocumentPreviewOriginalUrl(documentId: string): string {
  return `${API_BASE}/document/${documentId}/preview-original`;
}

export function getDocumentPreviewTranslatedUrl(documentId: string): string {
  return `${API_BASE}/document/${documentId}/preview-translated`;
}

// ── Studio Tài Liệu API ─────────────────────────────────────────────

export async function studioUpload(file: File, genre: string): Promise<StudioUploadResponse> {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('genre', genre);

  const response = await fetch(`${API_BASE}/studio/upload`, {
    method: 'POST',
    body: formData,
  });

  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || 'Studio upload failed');
  }

  return response.json();
}

export async function studioGetSession(sessionId: string): Promise<StudioSessionInfo> {
  const response = await fetch(`${API_BASE}/studio/${sessionId}`);
  if (!response.ok) throw new Error('Failed to get studio session');
  return response.json();
}

export async function studioGetChapter(sessionId: string, chapterIndex: number): Promise<StudioChapterDetail> {
  const response = await fetch(`${API_BASE}/studio/${sessionId}/chapter/${chapterIndex}`);
  if (!response.ok) throw new Error('Failed to get chapter');
  return response.json();
}

export async function studioRefineChapter(
  sessionId: string,
  chapterIndex: number,
  genre: string,
  glossary: string[],
): Promise<StudioRefineResponse> {
  const response = await fetch(`${API_BASE}/studio/${sessionId}/chapter/${chapterIndex}/refine`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ genre, glossary }),
  });

  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || 'Refine failed');
  }

  return response.json();
}

export async function studioChatChapter(
  sessionId: string,
  chapterIndex: number,
  userInstruction: string,
  genre: string,
  glossary: string[],
): Promise<StudioRefineResponse> {
  const response = await fetch(`${API_BASE}/studio/${sessionId}/chapter/${chapterIndex}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_instruction: userInstruction, genre, glossary }),
  });

  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || 'Chat refine failed');
  }

  return response.json();
}

export async function studioSaveChapter(
  sessionId: string,
  chapterIndex: number,
  refinedText: string,
  glossaryAdditions: string[] = [],
): Promise<void> {
  const response = await fetch(`${API_BASE}/studio/${sessionId}/chapter/${chapterIndex}/save`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refined_text: refinedText, glossary_additions: glossaryAdditions }),
  });

  if (!response.ok) throw new Error('Save failed');
}

export function studioExportUrl(sessionId: string): string {
  return `${API_BASE}/studio/${sessionId}/export`;
}
