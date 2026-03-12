'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import {
  DomainMode,
  StudioChapterDetail,
  StudioChapterInfo,
  convertChat,
  convertText,
  getDocumentDownloadUrl,
  getDocumentPreviewTranslatedUrl,
  studioChatChapter,
  studioExportUrl,
  studioGetChapter,
  studioGetSession,
  studioRefineChapter,
  studioSaveChapter,
  studioUpload,
  translate,
  translateDocumentFile,
  translateNovel,
} from '@/lib/api';

type MainTab = 'auto' | 'novel' | 'convert';
type ConvertSubTab = 'text' | 'studio';
type StudioView = 'upload' | 'working';
type WorkMode = 'text' | 'document';
type ExportFormat = 'txt' | 'docx' | 'pdf';
type DocStage = 'idle' | 'preview' | 'translating' | 'done';

const novelStyles = [
  'Tiên hiệp',
  'Huyền huyễn',
  'Đô thị',
  'Cổ đại',
  'Hiện đại',
  'Võng du',
  'Khoa huyễn',
];

const convertGenres = [
  'Tiên hiệp',
  'Huyền huyễn',
  'Đô thị',
  'Cổ đại',
  'Hiện đại',
  'Võng du',
  'Khoa huyễn',
];

const featureCards = [
  ['🔍', 'Tự động nhận diện ngôn ngữ', 'Phát hiện ngôn ngữ nguồn và dịch chính xác.'],
  ['📚', 'Dịch truyện chuyên sâu', 'Glossary + văn phong theo thể loại.'],
  ['✍️', 'Biên tập Convert thông minh', 'Trau chuốt bản dịch máy bằng AI.'],
  ['🔒', 'Nhất quán thuật ngữ', 'Giữ nguyên tên riêng xuyên suốt.'],
  ['🎭', 'Đa văn phong', 'Cổ đại, hiện đại, tiên hiệp tùy chọn.'],
  ['💬', 'Chat sửa bản dịch', 'Yêu cầu AI chỉnh sửa theo ý bạn.'],
] as const;

export function TranslationWorkspace() {
  // Main tab
  const [mainTab, setMainTab] = useState<MainTab>('auto');
  const [aiProvider, setAiProvider] = useState<string>('');

  // ─── AUTO DETECT tab ─────────────────────
  const [sourceLanguage, setSourceLanguage] = useState('en');
  const [targetLanguage, setTargetLanguage] = useState('vi');
  const [workMode, setWorkMode] = useState<WorkMode>('text');

  // text mode
  const [inputText, setInputText] = useState('');
  const [translatedText, setTranslatedText] = useState('');
  const [baselineText, setBaselineText] = useState('');
  const [showComparison, setShowComparison] = useState(false);
  const [textLoading, setTextLoading] = useState(false);

  // document mode
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [localPreviewUrl, setLocalPreviewUrl] = useState<string | null>(null);
  const [docStage, setDocStage] = useState<DocStage>('idle');
  const [documentId, setDocumentId] = useState<string | null>(null);
  const [availableExports, setAvailableExports] = useState<ExportFormat[]>([]);
  const [selectedExport, setSelectedExport] = useState<ExportFormat>('pdf');
  const [progress, setProgress] = useState(0);
  const [isDragOver, setIsDragOver] = useState(false);

  // ─── NOVEL tab ───────────────────────────
  const [novelSrc, setNovelSrc] = useState('en');
  const [novelTgt, setNovelTgt] = useState('vi');
  const [novelStyle, setNovelStyle] = useState('Tiên hiệp');
  const [novelGlossaryStr, setNovelGlossaryStr] = useState('');
  const [novelInput, setNovelInput] = useState('');
  const [novelOutput, setNovelOutput] = useState('');
  const [novelLoading, setNovelLoading] = useState(false);
  const [showNovelSettings, setShowNovelSettings] = useState(false);

  // ─── CONVERT tab ─────────────────────────
  const [convertSubTab, setConvertSubTab] = useState<ConvertSubTab>('text');
  const [convertGenre, setConvertGenre] = useState('Tiên hiệp');
  const [convertInput, setConvertInput] = useState('');
  const [convertInstructions, setConvertInstructions] = useState('');
  const [convertOutput, setConvertOutput] = useState('');
  const [convertLoading, setConvertLoading] = useState(false);

  // ─── STUDIO sub-tab ─────────────────────
  const [studioView, setStudioView] = useState<StudioView>('upload');
  const [studioSessionId, setStudioSessionId] = useState<string | null>(null);
  const [studioFilename, setStudioFilename] = useState('');
  const [studioGenre, setStudioGenre] = useState('Tiên hiệp');
  const [studioChapters, setStudioChapters] = useState<StudioChapterInfo[]>([]);
  const [studioGlossary, setStudioGlossary] = useState<string[]>([]);
  const [studioGlossaryStr, setStudioGlossaryStr] = useState('');
  const [studioActiveIdx, setStudioActiveIdx] = useState<number>(0);
  const [studioChapterContent, setStudioChapterContent] = useState('');
  const [studioChapterRefined, setStudioChapterRefined] = useState('');
  const [studioChapterTitle, setStudioChapterTitle] = useState('');
  const [studioChatInput, setStudioChatInput] = useState('');
  const [studioLoading, setStudioLoading] = useState(false);
  const [studioUploading, setStudioUploading] = useState(false);
  const [studioIsDragOver, setStudioIsDragOver] = useState(false);
  const studioFileRef = useRef<HTMLInputElement>(null);

  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const progressInterval = useRef<ReturnType<typeof setInterval> | null>(null);

  const canTranslateText = useMemo(() => inputText.trim().length > 0 && !textLoading, [inputText, textLoading]);

  // Fetch active AI provider on mount & poll every 30s
  useEffect(() => {
    function fetchProvider() {
      fetch('http://localhost:8000/health')
        .then(r => r.json())
        .then(d => {
          setAiProvider(d.translation_provider || 'google');
        })
        .catch(() => {
          setAiProvider('google');
        });
    }
    fetchProvider();
    const id = setInterval(fetchProvider, 30_000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    return () => {
      if (localPreviewUrl) URL.revokeObjectURL(localPreviewUrl);
    };
  }, [localPreviewUrl]);

  // ─── AUTO DETECT handlers ────────────────

  const handleFileSelect = useCallback((file: File) => {
    setLocalPreviewUrl(prev => { if (prev) URL.revokeObjectURL(prev); return null; });
    setSelectedFile(file);
    setDocumentId(null);
    setAvailableExports([]);
    setError(null);
    const url = URL.createObjectURL(file);
    setLocalPreviewUrl(url);
    setDocStage('preview');
  }, []);

  function handleDrop(e: React.DragEvent) {
    e.preventDefault();
    setIsDragOver(false);
    const file = e.dataTransfer.files[0];
    if (file) handleFileSelect(file);
  }

  async function handleTranslateText() {
    setTextLoading(true);
    setError(null);
    try {
      const result = await translate({
        text: inputText,
        source_language: sourceLanguage,
        target_language: targetLanguage,
        mode: 'auto' as DomainMode,
        terminology_locks: [],
        character_relations: [],
        use_context_memory: true,
      });
      setTranslatedText(result.translation);
      setBaselineText(result.comparison.baseline_translation);
    } catch {
      setError('Không thể dịch văn bản. Vui lòng kiểm tra backend.');
    } finally {
      setTextLoading(false);
    }
  }

  async function handleTranslateDocument() {
    if (!selectedFile) return;
    setDocStage('translating');
    setError(null);
    setDocumentId(null);
    setAvailableExports([]);
    setProgress(0);

    let p = 0;
    progressInterval.current = setInterval(() => {
      p += Math.random() * 8 + 2;
      if (p > 92) p = 92;
      setProgress(Math.round(p));
    }, 400);

    try {
      const result = await translateDocumentFile({
        file: selectedFile,
        sourceLanguage,
        targetLanguage,
        mode: 'auto' as DomainMode,
      });
      if (progressInterval.current) clearInterval(progressInterval.current);
      setProgress(100);
      setDocumentId(result.document_id);
      setAvailableExports(result.available_exports);
      setSelectedExport(result.available_exports.includes('pdf') ? 'pdf' : result.available_exports[0]);
      setTimeout(() => setDocStage('done'), 500);
    } catch {
      if (progressInterval.current) clearInterval(progressInterval.current);
      setError('Không thể xử lý tài liệu. Hãy thử lại.');
      setDocStage('preview');
    }
  }

  function triggerDownload() {
    if (!documentId) return;
    window.open(getDocumentDownloadUrl(documentId, selectedExport), '_blank');
  }

  function resetDocument() {
    if (localPreviewUrl) URL.revokeObjectURL(localPreviewUrl);
    setSelectedFile(null);
    setLocalPreviewUrl(null);
    setDocStage('idle');
    setDocumentId(null);
    setAvailableExports([]);
    setError(null);
    setProgress(0);
    if (fileInputRef.current) fileInputRef.current.value = '';
  }

  // ─── NOVEL handlers ─────────────────────

  async function handleNovelTranslate() {
    if (!novelInput.trim()) return;
    setNovelLoading(true);
    setError(null);
    try {
      const glossary = novelGlossaryStr
        .split(',')
        .map(s => s.trim())
        .filter(Boolean);
      const result = await translateNovel({
        text: novelInput,
        source_language: novelSrc,
        target_language: novelTgt,
        style: novelStyle,
        glossary,
        context: '',
      });
      setNovelOutput(result.translation);
    } catch {
      setError('Dịch truyện thất bại. Kiểm tra backend.');
    } finally {
      setNovelLoading(false);
    }
  }

  // ─── CONVERT handlers ───────────────────

  async function handleConvert() {
    if (!convertInput.trim()) return;
    setConvertLoading(true);
    setError(null);
    try {
      // If there's already a result, use chat refinement to apply new instructions
      if (convertOutput && convertInstructions.trim()) {
        const result = await convertChat({
          original_text: convertInput,
          previous_result: convertOutput,
          user_instruction: convertInstructions,
          genre: convertGenre,
        });
        setConvertOutput(result.result);
      } else {
        const result = await convertText({
          text: convertInput,
          genre: convertGenre,
          custom_instructions: convertInstructions,
        });
        setConvertOutput(result.result);
      }
    } catch {
      setError('Biên tập thất bại. Kiểm tra backend.');
    } finally {
      setConvertLoading(false);
    }
  }

  // ─── STUDIO handlers ───────────────────

  async function handleStudioFileSelect(file: File) {
    const ext = file.name.split('.').pop()?.toLowerCase();
    if (ext !== 'txt' && ext !== 'docx') {
      setError('Chỉ hỗ trợ file .txt và .docx');
      return;
    }
    setStudioUploading(true);
    setError(null);
    try {
      const result = await studioUpload(file, studioGenre);
      setStudioSessionId(result.session_id);
      setStudioFilename(result.filename);
      setStudioChapters(result.chapters);
      setStudioGlossary([]);
      setStudioGlossaryStr('');
      setStudioView('working');
      // Auto-load first chapter
      if (result.chapters.length > 0) {
        await loadStudioChapter(result.session_id, 0);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Upload thất bại.');
    } finally {
      setStudioUploading(false);
    }
  }

  async function loadStudioChapter(sessionId: string, index: number) {
    try {
      const detail = await studioGetChapter(sessionId, index);
      setStudioActiveIdx(index);
      setStudioChapterContent(detail.content);
      setStudioChapterRefined(detail.refined);
      setStudioChapterTitle(detail.title);
      setStudioChatInput('');
    } catch {
      setError('Không thể tải chương.');
    }
  }

  async function handleStudioRefine() {
    if (!studioSessionId) return;
    setStudioLoading(true);
    setError(null);
    try {
      const glossary = studioGlossaryStr
        .split(',')
        .map(s => s.trim())
        .filter(Boolean);
      const result = await studioRefineChapter(
        studioSessionId, studioActiveIdx, studioGenre, glossary,
      );
      setStudioChapterRefined(result.refined);
      // Refresh chapter list for status update
      const session = await studioGetSession(studioSessionId);
      setStudioChapters(session.chapters);
      setStudioGlossary(session.glossary);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Trau chuốt thất bại.');
    } finally {
      setStudioLoading(false);
    }
  }

  async function handleStudioChat() {
    if (!studioSessionId || !studioChatInput.trim()) return;
    setStudioLoading(true);
    setError(null);
    try {
      const glossary = studioGlossaryStr
        .split(',')
        .map(s => s.trim())
        .filter(Boolean);
      const result = await studioChatChapter(
        studioSessionId, studioActiveIdx, studioChatInput,
        studioGenre, glossary,
      );
      setStudioChapterRefined(result.refined);
      setStudioChatInput('');
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Sửa lại thất bại.');
    } finally {
      setStudioLoading(false);
    }
  }

  async function handleStudioSaveAndNext() {
    if (!studioSessionId || !studioChapterRefined) return;
    setStudioLoading(true);
    setError(null);
    try {
      const glossaryAdditions = studioGlossaryStr
        .split(',')
        .map(s => s.trim())
        .filter(Boolean);
      await studioSaveChapter(
        studioSessionId, studioActiveIdx,
        studioChapterRefined, glossaryAdditions,
      );
      // Refresh session
      const session = await studioGetSession(studioSessionId);
      setStudioChapters(session.chapters);
      setStudioGlossary(session.glossary);
      // Auto-advance to next chapter
      const nextIdx = studioActiveIdx + 1;
      if (nextIdx < session.chapters.length) {
        await loadStudioChapter(studioSessionId, nextIdx);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Lưu thất bại.');
    } finally {
      setStudioLoading(false);
    }
  }

  function handleStudioExport() {
    if (!studioSessionId) return;
    window.open(studioExportUrl(studioSessionId), '_blank');
  }

  function resetStudio() {
    setStudioView('upload');
    setStudioSessionId(null);
    setStudioFilename('');
    setStudioChapters([]);
    setStudioGlossary([]);
    setStudioGlossaryStr('');
    setStudioActiveIdx(0);
    setStudioChapterContent('');
    setStudioChapterRefined('');
    setStudioChapterTitle('');
    setStudioChatInput('');
    if (studioFileRef.current) studioFileRef.current.value = '';
  }

  // ─── RENDER: Document sub-components ─────

  function renderDocumentIdle() {
    return (
      <div
        className={`doc-dropzone${isDragOver ? ' drag-over' : ''}`}
        onDrop={handleDrop}
        onDragOver={(e) => { e.preventDefault(); setIsDragOver(true); }}
        onDragLeave={() => setIsDragOver(false)}
        onClick={() => fileInputRef.current?.click()}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.docx,.txt"
          className="sr-only"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) handleFileSelect(file);
          }}
        />
        <div className="dropzone-icon">
          <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" strokeWidth="1.5">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
            <polyline points="14 2 14 8 20 8" />
            <line x1="12" y1="18" x2="12" y2="12" />
            <polyline points="9 15 12 12 15 15" />
          </svg>
        </div>
        <p className="dropzone-title">Tải tài liệu lên để dịch</p>
        <p className="dropzone-sub">PDF, DOCX, TXT &middot; Kéo thả hoặc click để chọn</p>
      </div>
    );
  }

  function renderDocumentPreview() {
    if (!localPreviewUrl || !selectedFile) return null;
    const isPdf = selectedFile.name.toLowerCase().endsWith('.pdf');
    return (
      <div className="doc-viewer-wrap">
        <div className="doc-viewer-toolbar">
          <div className="doc-info">
            <span className="doc-filename">{selectedFile.name}</span>
            <span className="doc-size">{Math.ceil(selectedFile.size / 1024)} KB</span>
          </div>
          <div className="doc-viewer-actions">
            <button className="translate-btn" onClick={handleTranslateDocument}>Dịch tài liệu</button>
            <button className="btn-ghost" onClick={resetDocument}>Hủy</button>
          </div>
        </div>
        <div className="doc-viewer-frame">
          {isPdf ? (
            <iframe src={localPreviewUrl} title="Original document" />
          ) : (
            <div className="doc-non-pdf">
              <div className="doc-file-icon">📄</div>
              <p className="doc-file-name-big">{selectedFile.name}</p>
              <p className="doc-file-hint">Nhấn &quot;Dịch tài liệu&quot; để bắt đầu.</p>
            </div>
          )}
        </div>
      </div>
    );
  }

  function renderTranslating() {
    return (
      <div className="doc-translating">
        <div className="translating-icon">
          <svg width="56" height="56" viewBox="0 0 24 24" fill="none" stroke="#2563eb" strokeWidth="1.5">
            <path d="M5 8l6 6" /><path d="M4 14l6-6 2-3" /><path d="M2 5h12" /><path d="M7 2h1" />
            <path d="M22 22l-5-10-5 10" /><path d="M14 18h6" />
          </svg>
        </div>
        <h3 className="translating-title">Đang dịch tài liệu...</h3>
        <p className="translating-sub">
          {aiProvider === 'gemini' ? 'Gemini AI đang xử lý' : 'LinguaMind AI đang xử lý'}
        </p>
        <div className="progress-track">
          <div className="progress-fill" style={{ width: `${progress}%` }} />
        </div>
        <span className="progress-pct">{progress}%</span>
        <div className="bouncing-dots"><span /><span /><span /></div>
      </div>
    );
  }

  function renderTranslatedDocument() {
    if (!documentId) return null;
    const previewUrl = getDocumentPreviewTranslatedUrl(documentId);
    return (
      <div className="doc-viewer-wrap">
        <div className="doc-viewer-toolbar">
          <div className="doc-info">
            <span className="doc-filename">Bản dịch hoàn tất</span>
            <span className="doc-size">{selectedFile?.name}</span>
          </div>
          <div className="doc-viewer-actions">
            <select value={selectedExport} onChange={(e) => setSelectedExport(e.target.value as ExportFormat)}>
              {availableExports.map(fmt => <option value={fmt} key={fmt}>{fmt.toUpperCase()}</option>)}
            </select>
            <button className="translate-btn" onClick={triggerDownload}>Tải xuống</button>
            <button className="btn-ghost" onClick={resetDocument}>Dịch tài liệu khác</button>
          </div>
        </div>
        <div className="doc-viewer-frame">
          <iframe src={previewUrl} title="Translated document" />
        </div>
      </div>
    );
  }

  // ─── MAIN RENDER ─────────────────────────

  return (
    <main>
      <header className="topbar">
        <div className="shell topbar-inner">
          <div className="brand">
            <span className="brand-icon">L</span>
            <span className="brand-text">LinguaMind <strong>AI</strong></span>
          </div>
          <div className="topbar-right">
            {aiProvider && (
              <div className={`provider-badge ${aiProvider === 'gemini' ? 'provider-gemini' : 'provider-google'}`}>
                <span className="provider-dot" />
                <span className="provider-name">{aiProvider === 'gemini' ? 'Gemini 2.5 Flash' : 'Google Translate'}</span>
              </div>
            )}
            <nav className="top-nav">
              <a href="#workspace">Workspace</a>
              <a href="#features">Features</a>
              <a href="https://github.com" target="_blank" rel="noreferrer">GitHub</a>
            </nav>
          </div>
        </div>
      </header>

      <section className="hero shell">
        <div className="hero-left">
          <span className="badge">• AI Translation Platform</span>
          <h1>Hệ thống dịch AI<br /><span>đa năng</span></h1>
          <p>Dịch văn bản, tài liệu, truyện và biên tập convert<br />với AI thông minh và glossary tùy chỉnh.</p>
          <a href="#workspace" className="cta-btn">Bắt đầu dịch ngay →</a>
        </div>
        <div className="hero-right">
          <div className="hero-preview">
            <div className="preview-dots"><span /><span /><span /></div>
            <div className="preview-grid">
              <div>
                <h4>VĂN BẢN GỐC · EN</h4>
                <p>The sect master raised his hand, a surge of spiritual energy emanating from his core...</p>
              </div>
              <div>
                <h4>BẢN DỊCH · VI</h4>
                <p>Chưởng môn giơ tay, một luồng linh khí mạnh mẽ tỏa ra từ đan điền...</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section id="workspace" className="workspace shell">
        <h2>Workspace dịch thuật</h2>
        <p className="ws-subtitle">Nhập văn bản hoặc tải tài liệu — hệ thống tự nhận diện lĩnh vực và tối ưu bản dịch</p>

        {/* ── 3 Main Tabs ── */}
        <div className="main-tabs">
          <button className={mainTab === 'auto' ? 'active' : ''} onClick={() => { setMainTab('auto'); setError(null); }}>
            Auto Detect
          </button>
          <button className={mainTab === 'novel' ? 'active' : ''} onClick={() => { setMainTab('novel'); setError(null); }}>
            Dịch Truyện
          </button>
          <button className={mainTab === 'convert' ? 'active' : ''} onClick={() => { setMainTab('convert'); setError(null); }}>
            Biên Tập Convert
          </button>
        </div>

        {/* ═══════════════ AUTO DETECT TAB ═══════════════ */}
        {mainTab === 'auto' && (
          <>
            <div className="mode-switch">
              <button className={workMode === 'text' ? 'active' : ''} onClick={() => setWorkMode('text')}>Dịch văn bản</button>
              <button className={workMode === 'document' ? 'active' : ''} onClick={() => setWorkMode('document')}>Dịch tài liệu</button>
            </div>

            {workMode === 'text' && (
              <>
                <div className="toolbar">
                  <select value={sourceLanguage} onChange={e => setSourceLanguage(e.target.value)}>
                    <option value="en">English</option>
                    <option value="vi">Tiếng Việt</option>
                    <option value="zh">中文</option>
                    <option value="ja">日本語</option>
                    <option value="ko">한국어</option>
                    <option value="fr">Français</option>
                  </select>
                  <span className="arrow">→</span>
                  <select value={targetLanguage} onChange={e => setTargetLanguage(e.target.value)}>
                    <option value="vi">Tiếng Việt</option>
                    <option value="en">English</option>
                    <option value="zh">中文</option>
                    <option value="ja">日本語</option>
                    <option value="ko">한국어</option>
                    <option value="fr">Français</option>
                  </select>
                </div>

                <div className="panes">
                  <div className="pane">
                    <div className="pane-header">
                      <h3>VĂN BẢN GỐC</h3>
                      <span className="char-count">{inputText.length} ký tự</span>
                    </div>
                    <textarea
                      value={inputText}
                      placeholder="Nhập hoặc dán văn bản cần dịch vào đây..."
                      onChange={e => setInputText(e.target.value)}
                    />
                  </div>
                  <div className="pane">
                    <div className="pane-header">
                      <h3>BẢN DỊCH</h3>
                    </div>
                    <textarea
                      value={translatedText}
                      readOnly
                      placeholder={textLoading ? 'Đang dịch...' : 'Bản dịch sẽ hiển thị tại đây...'}
                    />
                  </div>
                </div>

                <div className="workspace-actions">
                  <label className="compare-check">
                    <input type="checkbox" checked={showComparison} onChange={e => setShowComparison(e.target.checked)} />
                    So sánh với bản dịch thông thường
                  </label>
                  <button className="translate-btn" disabled={!canTranslateText} onClick={handleTranslateText}>
                    {textLoading ? 'Đang dịch...' : 'Dịch'}
                  </button>
                </div>

                {showComparison && baselineText && (
                  <div className="compare-panel">
                    <div><h4>Bản dịch thường</h4><p>{baselineText}</p></div>
                    <div><h4>LinguaMind</h4><p>{translatedText}</p></div>
                  </div>
                )}
              </>
            )}

            {workMode === 'document' && (
              <div className="doc-section">
                {docStage === 'idle' && renderDocumentIdle()}
                {docStage === 'preview' && renderDocumentPreview()}
                {docStage === 'translating' && renderTranslating()}
                {docStage === 'done' && renderTranslatedDocument()}
              </div>
            )}
          </>
        )}

        {/* ═══════════════ NOVEL TAB ═══════════════ */}
        {mainTab === 'novel' && (
          <>
            <div className="mode-switch">
              <button className={workMode === 'text' ? 'active' : ''} onClick={() => setWorkMode('text')}>Dịch văn bản</button>
              <button className={workMode === 'document' ? 'active' : ''} onClick={() => setWorkMode('document')}>Dịch tài liệu</button>
            </div>

            <div className="toolbar">
              <select value={novelSrc} onChange={e => setNovelSrc(e.target.value)}>
                <option value="en">English</option>
                <option value="zh">中文</option>
                <option value="ja">日本語</option>
                <option value="ko">한국어</option>
              </select>
              <span className="arrow">→</span>
              <span className="tgt-fixed">Tiếng Việt</span>
              <select value={novelStyle} onChange={e => setNovelStyle(e.target.value)} className="style-select">
                {novelStyles.map(s => <option key={s} value={s}>{s}</option>)}
              </select>
              <button className="btn-ghost btn-sm" onClick={() => setShowNovelSettings(!showNovelSettings)}>
                Cài đặt
              </button>
            </div>

            <div className="novel-layout">
              <div className="novel-main">
                <div className="panes">
                  <div className="pane">
                    <div className="pane-header">
                      <h3>VĂN BẢN GỐC</h3>
                      <span className="char-count">{novelInput.length} ký tự</span>
                    </div>
                    <textarea
                      value={novelInput}
                      placeholder="Dán nội dung truyện cần dịch vào đây..."
                      onChange={e => setNovelInput(e.target.value)}
                    />
                  </div>
                  <div className="pane">
                    <div className="pane-header">
                      <h3>BẢN DỊCH</h3>
                    </div>
                    <textarea
                      value={novelOutput}
                      readOnly
                      placeholder={novelLoading ? 'Đang dịch...' : 'Bản dịch sẽ hiển thị tại đây...'}
                    />
                  </div>
                </div>

                <div className="workspace-actions center">
                  <button
                    className="translate-btn"
                    disabled={!novelInput.trim() || novelLoading}
                    onClick={handleNovelTranslate}
                  >
                    {novelLoading ? 'Đang dịch...' : 'Dịch truyện'}
                  </button>
                </div>
              </div>

              {showNovelSettings && (
                <div className="novel-sidebar">
                  <h3>CÀI ĐẶT DỊCH TRUYỆN</h3>
                  <label>Glossary (tên riêng giữ nguyên)</label>
                  <textarea
                    className="glossary-input"
                    value={novelGlossaryStr}
                    onChange={e => setNovelGlossaryStr(e.target.value)}
                    placeholder={'VD: Lăng Thiên, Thiên Long Môn, ...'}
                  />
                  <small>Cách nhau bằng dấu phẩy</small>
                </div>
              )}
            </div>
          </>
        )}

        {/* ═══════════════ CONVERT TAB ═══════════════ */}
        {mainTab === 'convert' && (
          <>
            {/* Sub-tabs */}
            <div className="convert-sub-tabs">
              <button
                className={convertSubTab === 'text' ? 'active' : ''}
                onClick={() => { setConvertSubTab('text'); setError(null); }}
              >
                Biên tập văn bản
              </button>
              <button
                className={convertSubTab === 'studio' ? 'active' : ''}
                onClick={() => { setConvertSubTab('studio'); setError(null); }}
              >
                Studio tài liệu
              </button>
            </div>

            {/* ── Text Convert sub-tab ── */}
            {convertSubTab === 'text' && (
              <div className="convert-layout">
                <div className="convert-col">
                  <div className="pane-header">
                    <h3>VĂN BẢN CONVERT</h3>
                    <span className="char-count">{convertInput.length} ký tự</span>
                  </div>
                  <textarea
                    className="convert-textarea"
                    value={convertInput}
                    onChange={e => setConvertInput(e.target.value)}
                    placeholder="Dán văn bản convert vào đây (máy dịch thô, cần biên tập)..."
                  />
                </div>

                <div className="convert-col convert-middle">
                  <div className="pane-header"><h3>THỂ LOẠI</h3></div>
                  <select value={convertGenre} onChange={e => setConvertGenre(e.target.value)} className="genre-select">
                    {convertGenres.map(g => <option key={g} value={g}>{g}</option>)}
                  </select>

                  <div className="pane-header" style={{ marginTop: 16 }}><h3>YÊU CẦU</h3></div>
                  <textarea
                    className="convert-instructions"
                    value={convertInstructions}
                    onChange={e => setConvertInstructions(e.target.value)}
                    placeholder={'Yêu cầu đặc biệt (tuỳ chọn)...\nVD: Giữ nguyên tên riêng, dùng văn phong cổ...'}
                  />

                  <button
                    className="translate-btn convert-btn"
                    disabled={!convertInput.trim() || convertLoading}
                    onClick={handleConvert}
                  >
                    {convertLoading ? 'Đang biên tập...' : convertOutput ? 'Sửa lại' : 'Bắt đầu biên tập'}
                  </button>
                </div>

                <div className="convert-col">
                  <div className="pane-header"><h3>KẾT QUẢ BIÊN TẬP</h3></div>
                  <textarea
                    className="convert-textarea"
                    value={convertOutput}
                    readOnly
                    placeholder="Kết quả biên tập sẽ hiển thị tại đây"
                  />
                </div>
              </div>
            )}

            {/* ── Studio tài liệu sub-tab ── */}
            {convertSubTab === 'studio' && (
              <>
                {studioView === 'upload' && (
                  <div className="studio-upload-area">
                    <div className="studio-genre-row">
                      <label>Thể loại:</label>
                      <select value={studioGenre} onChange={e => setStudioGenre(e.target.value)} className="genre-select">
                        {convertGenres.map(g => <option key={g} value={g}>{g}</option>)}
                      </select>
                    </div>
                    <div
                      className={`studio-dropzone${studioIsDragOver ? ' drag-over' : ''}`}
                      onDrop={(e) => {
                        e.preventDefault();
                        setStudioIsDragOver(false);
                        const f = e.dataTransfer.files[0];
                        if (f) handleStudioFileSelect(f);
                      }}
                      onDragOver={(e) => { e.preventDefault(); setStudioIsDragOver(true); }}
                      onDragLeave={() => setStudioIsDragOver(false)}
                      onClick={() => studioFileRef.current?.click()}
                    >
                      <input
                        ref={studioFileRef}
                        type="file"
                        accept=".txt,.docx"
                        className="sr-only"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) handleStudioFileSelect(f);
                        }}
                      />
                      <div className="studio-drop-icon">
                        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" strokeWidth="1.5">
                          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                          <polyline points="14 2 14 8 20 8" />
                          <line x1="12" y1="18" x2="12" y2="12" />
                          <polyline points="9 15 12 12 15 15" />
                        </svg>
                      </div>
                      <p className="studio-drop-title">
                        {studioUploading ? 'Đang tải lên...' : 'Tải lên file truyện'}
                      </p>
                      <p className="studio-drop-sub">Hỗ trợ .txt và .docx &middot; Kéo thả hoặc click</p>
                      <button
                        className="translate-btn studio-choose-btn"
                        onClick={(e) => { e.stopPropagation(); studioFileRef.current?.click(); }}
                        disabled={studioUploading}
                      >
                        Chọn file
                      </button>
                    </div>
                  </div>
                )}

                {studioView === 'working' && (
                  <div className="studio-layout">
                    {/* ── Chapter sidebar ── */}
                    <div className="studio-sidebar">
                      <div className="studio-sidebar-header">
                        <h3>CHƯƠNG</h3>
                        <span className="studio-file-badge">{studioFilename}</span>
                      </div>
                      <div className="studio-chapter-list">
                        {studioChapters.map((ch) => (
                          <button
                            key={ch.index}
                            className={`studio-chapter-item${ch.index === studioActiveIdx ? ' active' : ''}`}
                            onClick={() => {
                              if (studioSessionId) loadStudioChapter(studioSessionId, ch.index);
                            }}
                          >
                            <span className="studio-status-dot">
                              {ch.status === 'done' ? '🟢' : ch.status === 'processing' ? '🟡' : '⚪'}
                            </span>
                            <span className="studio-chapter-title">{ch.title}</span>
                          </button>
                        ))}
                      </div>

                      <div className="studio-sidebar-settings">
                        <label>Thể loại</label>
                        <select value={studioGenre} onChange={e => setStudioGenre(e.target.value)} className="genre-select">
                          {convertGenres.map(g => <option key={g} value={g}>{g}</option>)}
                        </select>
                        <label style={{ marginTop: 10 }}>Glossary</label>
                        <textarea
                          className="studio-glossary"
                          value={studioGlossaryStr}
                          onChange={e => setStudioGlossaryStr(e.target.value)}
                          placeholder="Lăng Thiên, Thiên Long Môn, ..."
                        />
                        {studioGlossary.length > 0 && (
                          <div className="studio-glossary-acc">
                            <small>Đã tích lũy: {studioGlossary.join(', ')}</small>
                          </div>
                        )}
                      </div>

                      <div className="studio-sidebar-actions">
                        <button className="translate-btn studio-export-btn" onClick={handleStudioExport}>
                          Xuất .docx
                        </button>
                        <button className="btn-ghost" onClick={resetStudio}>Đóng dự án</button>
                      </div>
                    </div>

                    {/* ── Editor area ── */}
                    <div className="studio-editor">
                      <div className="studio-editor-header">
                        <h3>{studioChapterTitle}</h3>
                        <span className="char-count">
                          {studioChapters[studioActiveIdx]?.status === 'done' ? '🟢 Đã xong' :
                           studioChapters[studioActiveIdx]?.status === 'processing' ? '🟡 Đang xử lý' :
                           '⚪ Chưa làm'}
                        </span>
                      </div>

                      <div className="studio-panes">
                        <div className="studio-pane">
                          <div className="pane-header"><h3>NỘI DUNG GỐC</h3></div>
                          <textarea
                            className="studio-textarea"
                            value={studioChapterContent}
                            readOnly
                            placeholder="Nội dung chương gốc..."
                          />
                        </div>
                        <div className="studio-pane">
                          <div className="pane-header"><h3>KẾT QUẢ TRAU CHUỐT</h3></div>
                          <textarea
                            className="studio-textarea"
                            value={studioChapterRefined}
                            onChange={e => setStudioChapterRefined(e.target.value)}
                            placeholder={studioLoading ? 'Đang xử lý...' : 'Nhấn "Trau chuốt" để bắt đầu...'}
                          />
                        </div>
                      </div>

                      <div className="studio-actions">
                        <button
                          className="translate-btn"
                          disabled={!studioChapterContent || studioLoading}
                          onClick={handleStudioRefine}
                        >
                          {studioLoading ? 'Đang xử lý...' : studioChapterRefined ? 'Trau chuốt lại' : 'Trau chuốt'}
                        </button>

                        {studioChapterRefined && (
                          <>
                            <div className="studio-chat-row">
                              <input
                                type="text"
                                value={studioChatInput}
                                onChange={e => setStudioChatInput(e.target.value)}
                                placeholder="Yêu cầu chỉnh sửa thêm..."
                                onKeyDown={e => { if (e.key === 'Enter') handleStudioChat(); }}
                              />
                              <button
                                className="translate-btn"
                                disabled={!studioChatInput.trim() || studioLoading}
                                onClick={handleStudioChat}
                              >
                                Sửa
                              </button>
                            </div>

                            <button
                              className="translate-btn studio-save-btn"
                              disabled={studioLoading}
                              onClick={handleStudioSaveAndNext}
                            >
                              {studioActiveIdx < studioChapters.length - 1
                                ? `Lưu & Chuyển Chương ${studioActiveIdx + 2}`
                                : 'Lưu chương cuối'}
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}
          </>
        )}

        {error && <p className="error-text">{error}</p>}
      </section>

      <section id="features" className="features shell">
        <span className="badge">TÍNH NĂNG</span>
        <h2>Được thiết kế cho độ chính xác</h2>
        <p>Mỗi tính năng được xây dựng để giải quyết những thách thức thực sự trong dịch thuật chuyên nghiệp</p>
        <div className="feature-grid">
          {featureCards.map(([icon, title, description]) => (
            <article className="feature-card" key={title}>
              <span className="icon">{icon}</span>
              <h3>{title}</h3>
              <p>{description}</p>
            </article>
          ))}
        </div>
      </section>

      <footer className="footer">
        <div className="shell footer-inner">
          <div className="brand">
            <span className="brand-icon">L</span>
            <span className="brand-text">LinguaMind <strong>AI</strong></span>
            <small>Research · 2026</small>
          </div>
          <div className="footer-links">
            <a href="#">About</a>
            <a href="#">Contact</a>
            <a href="https://github.com" target="_blank" rel="noreferrer">GitHub</a>
          </div>
          <small>Built for research &amp; portfolio purposes</small>
        </div>
      </footer>
    </main>
  );
}
