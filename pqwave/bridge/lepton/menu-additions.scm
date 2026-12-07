;; pqwave menu additions for lepton-schematic.
;; Load via user gschemrc: add (load "/path/to/menu-additions.scm") to
;;   ~/.config/lepton-eda/gschemrc
;; VERSION: 12

(use-modules (srfi srfi-1) (srfi srfi-13) (ice-9 textual-ports)
             (lepton page) (lepton log)
             (schematic menu) (schematic dialog))

;; Helper: given a full .sch path, return (dir . basename-without-ext).
(define (pqwave-path-parts filename)
  (let* ((idx (or (string-rindex filename #\.) (string-length filename)))
         (base (substring filename 0 idx))
         (slash (string-rindex base #\/))
         (dir (if slash (substring base 0 slash) "."))
         (name (if slash (substring base (+ 1 slash)) base)))
    (cons dir name)))

(define (pqwave-read-file path)
  (call-with-input-file path get-string-all))

(define (pqwave-write-file path text)
  (call-with-output-file path (lambda (port) (display text port))))

;; Run THUNK with DIR as cwd (restored afterwards).  spice-sdb emits
;; ``.INCLUDE ./Simulation.cmd`` relative to the schematic, and ngspice
;; resolves it relative to its cwd.
(define (pqwave-with-cwd dir thunk)
  (let ((old (getcwd)))
    (dynamic-wind
      (lambda () (chdir dir))
      thunk
      (lambda () (chdir old)))))

;; Last occurrence of NEEDLE in HAY (string-rindex only takes a char).
(define (pqwave-last-index hay needle)
  (let loop ((start 0) (found #f))
    (let ((pos (string-contains hay needle start)))
      (if pos
          (loop (+ pos 1) pos)
          found))))

;; Quote S for safe use as one POSIX shell word.
(define (pqwave-sh-quote s)
  (call-with-output-string
    (lambda (port)
      (display #\' port)
      (string-for-each
        (lambda (c)
          (if (char=? c #\')
              (display "'\\''" port)
              (display c port)))
        s)
      (display #\' port))))

;; Last LIMIT characters of PATH, with a marker when truncated.  Returns
;; "" when PATH does not exist.
(define (pqwave-tail path limit)
  (if (file-exists? path)
      (let ((text (pqwave-read-file path)))
        (if (> (string-length text) limit)
            (string-append "...\n"
                           (substring text (- (string-length text) limit)))
            text))
      ""))

;; Export CIR from FILENAME (a path relative to RUN-DIR) with
;; lepton-netlist.  Returns #t only when lepton-netlist exits 0 *and*
;; wrote a non-empty netlist.  Any previous CIR is removed first, so a
;; failure can never leave a stale netlist behind.  Combined stdout and
;; stderr go to LOG.
(define (pqwave-export-netlist run-dir filename cir log)
  (when (file-exists? cir) (delete-file cir))
  (let ((status
         (pqwave-with-cwd
          run-dir
          (lambda ()
            (system* "sh" "-c"
              (string-append
               "lepton-netlist -g spice-sdb -o " (pqwave-sh-quote cir)
               " " (pqwave-sh-quote filename)
               " > " (pqwave-sh-quote log) " 2>&1"))))))
    (and status
         (zero? status)
         (file-exists? cir)
         (> (stat:size (stat cir)) 0))))

;; Report a failed export, quoting the tail of lepton-netlist's output.
(define (pqwave-netlist-failure cir log)
  (schematic-error-dialog
   (string-append "SPICE netlist failed:\n" cir)
   #:secondary-text
   (string-append
    "lepton-netlist did not write a netlist. Its output:\n\n"
    (let ((tail (pqwave-tail log 1200)))
      (if (string=? tail "") "(no output)" tail))
    "\n\nFull log: " log)))

;; ---- control-block line helpers ----

(define (pqwave-skip-ws s i)
  (let ((n (string-length s)))
    (let loop ((i i))
      (if (and (< i n) (char-whitespace? (string-ref s i)))
          (loop (+ i 1))
          i))))

(define (pqwave-token-end s i)
  (let ((n (string-length s)))
    (let loop ((i i))
      (if (and (< i n) (not (char-whitespace? (string-ref s i))))
          (loop (+ i 1))
          i))))

(define (pqwave-line-token line)
  (let* ((start (pqwave-skip-ws line 0))
         (end (pqwave-token-end line start)))
    (string-downcase (substring line start end))))

(define (pqwave-write-line? line)
  (string=? (pqwave-line-token line) "write"))

(define (pqwave-any-line? text pred)
  (let loop ((start 0))
    (let ((nl (string-index text #\newline start)))
      (if nl
          (or (pred (substring text start nl)) (loop (+ nl 1)))
          (pred (substring text start))))))

(define (pqwave-map-lines text proc)
  (let loop ((start 0) (out '()))
    (let ((nl (string-index text #\newline start)))
      (if nl
          (loop (+ nl 1) (cons (proc (substring text start nl)) out))
          (string-join (reverse (cons (proc (substring text start)) out))
                       "\n")))))

(define (pqwave-unquote token)
  (let ((n (string-length token)))
    (if (and (>= n 2)
             (let ((first (string-ref token 0))
                   (last (string-ref token (- n 1))))
               (or (and (char=? first #\') (char=? last #\'))
                   (and (char=? first #\") (char=? last #\")))))
        (substring token 1 (- n 1))
        token)))

(define (pqwave-relative-target? token)
  (let ((target (pqwave-unquote token)))
    (and (> (string-length target) 0)
         (not (char=? (string-ref target 0) #\/))
         (not (char=? (string-ref target 0) #\$)))))

;; End of the write file argument, honouring a quoted path with spaces.
(define (pqwave-write-arg-end line arg-start)
  (let ((n (string-length line)))
    (if (>= arg-start n)
        n
        (let ((first (string-ref line arg-start)))
          (if (or (char=? first #\') (char=? first #\"))
              (let ((close (string-index line first (+ arg-start 1))))
                (if close (+ close 1)
                    (pqwave-token-end line arg-start)))
              (pqwave-token-end line arg-start))))))

;; Replace a relative file argument of a ``write`` line with RAW.
(define (pqwave-rewrite-write-line line raw)
  (if (not (pqwave-write-line? line))
      line
      (let* ((n (string-length line))
             (start (pqwave-skip-ws line 0))
             (arg-start (pqwave-skip-ws line (+ start 5))))
        (if (>= arg-start n)
            line
            (let* ((arg-end (pqwave-write-arg-end line arg-start))
                   (token (substring line arg-start arg-end)))
              (if (pqwave-relative-target? token)
                  (string-append (substring line 0 arg-start)
                                 "'" raw "'"
                                 (substring line arg-end))
                  line))))))

;; Offset of the first destroy/reset/exit line, else ENDC.  A write placed
;; after ``exit`` is dead code, and after destroy/reset there may be no
;; current plot left to write.
(define (pqwave-cleanup-index netlist endc)
  (let loop ((start 0))
    (if (>= start endc)
        endc
        (let* ((nl (string-index netlist #\newline start))
               (stop (if nl nl (string-length netlist)))
               (token (pqwave-line-token (substring netlist start stop))))
          (if (or (string=? token "destroy")
                  (string=? token "reset")
                  (string=? token "exit"))
              start
              (if nl (loop (+ nl 1)) endc))))))

;; ngspice batch mode ignores ``plot`` and does not fill ``-r`` from
;; control-block analyses.  Add a ``write '<raw>' all`` so the requested
;; raw is produced.  Single quotes are required: ngspice treats double
;; quotes literally in ``write``.
(define (pqwave-inject-write netlist raw)
  (let* ((escaped (string-delete #\' raw))
         (command (string-append "  write '" escaped "' all\n")))
    (if (string-contains netlist command)
        netlist
        (let ((endc (pqwave-last-index netlist ".endc")))
          (cond
            ;; A user control block that already writes output: redirect its
            ;; relative targets into the simulation dir instead of adding a
            ;; second write (which may sit after ``exit`` and never run).
            ((and endc (string-contains netlist ".control")
                  (pqwave-any-line? netlist pqwave-write-line?))
             (pqwave-map-lines
              netlist
              (lambda (line) (pqwave-rewrite-write-line line escaped))))
            ;; Inline control block without a write: insert before the first
            ;; destroy/reset/exit, or before ``.endc`` when it has none.
            ((and endc (string-contains netlist ".control"))
             (let ((pos (pqwave-cleanup-index netlist endc)))
               (string-append (substring netlist 0 pos)
                              command
                              (substring netlist pos))))
            (else
             ;; Analyses may live in an included file: add a block at the end.
             ;; Match a whole ``.end`` line, not a subcircuit's ``.ends``.
             (let* ((block (string-append "\n.control\n" command ".endc\n"))
                    (end-line
                     (or (pqwave-last-index netlist "\n.end\n")
                         (if (string-suffix? "\n.end" netlist)
                             (- (string-length netlist) 5)
                             #f))))
               (if end-line
                   (string-append (substring netlist 0 end-line)
                                  "\n" block
                                  (substring netlist end-line))
                   (string-append netlist block)))))))))

(define (&spice-netlist)
  (let* ((page (active-page))
         (filename (if page (page-filename page) #f)))
    (when filename
      (let* ((parts (pqwave-path-parts filename))
             (dir (car parts))
             (name (cdr parts))
             (sim-dir (string-append dir "/simulation"))
             (cir (string-append sim-dir "/" name ".cir"))
             (log (string-append sim-dir "/" name ".netlist.log")))
        (system* "mkdir" "-p" sim-dir)
        (catch #t
          (lambda ()
            (if (pqwave-export-netlist dir filename cir log)
                (begin
                  (when (file-exists? log) (delete-file log))
                  (schematic-message-dialog
                   (string-append "SPICE netlist written:\n" cir)))
                (pqwave-netlist-failure cir log)))
          (lambda (key . args)
            (schematic-error-dialog
             (string-append "SPICE netlist failed:\n"
                            (format #f "~A ~A" key args))
             #:secondary-text
             "Check the lepton-schematic log for details.")))))))

(define (&sim-ngspice)
  (let* ((page (active-page))
         (filename (if page (page-filename page) #f)))
    (when filename
      (let* ((parts (pqwave-path-parts filename))
             (dir (car parts))
             (name (cdr parts))
             (sim-dir (string-append dir "/simulation"))
             (cir (string-append sim-dir "/" name ".cir"))
             (log (string-append sim-dir "/" name ".netlist.log"))
             (sim-log (string-append sim-dir "/" name ".sim.log"))
             (raw (string-append sim-dir "/" name ".raw")))
        (system* "mkdir" "-p" sim-dir)
        (catch #t
          (lambda ()
            ;; Never simulate a stale netlist: the export must succeed first.
            (if (not (pqwave-export-netlist dir filename cir log))
                (pqwave-netlist-failure cir log)
                (begin
                  (when (file-exists? log) (delete-file log))
                  ;; Run from the schematic dir so .INCLUDE ./Simulation.cmd
                  ;; resolves, and add an explicit write of the current plot
                  ;; (batch ngspice ignores the control block's ``plot``).
                  (let ((status
                         (pqwave-with-cwd
                          dir
                          (lambda ()
                            (pqwave-write-file
                             cir
                             (pqwave-inject-write (pqwave-read-file cir) raw))
                            (when (file-exists? raw) (delete-file raw))
                            ;; Capture ngspice's diagnostics so the failure
                            ;; dialog can name a file the user can open, not
                            ;; just the terminal that launched lepton-schematic.
                            (system* "sh" "-c"
                              (string-append
                               "ngspice -b " (pqwave-sh-quote cir)
                               " > " (pqwave-sh-quote sim-log) " 2>&1"))))))
                    (if (and status (= status 0)
                             (file-exists? raw)
                             (> (stat:size (stat raw)) 0))
                        (begin
                          (when (file-exists? sim-log) (delete-file sim-log))
                          (schematic-message-dialog
                           (string-append "Simulation complete:\n" raw)))
                        (schematic-error-dialog
                         (string-append "Simulation produced no raw file:\n" raw)
                         #:secondary-text
                         (string-append
                          "ngspice did not produce data. Its output:\n\n"
                          (let ((tail (pqwave-tail sim-log 1200)))
                            (if (string=? tail "") "(no output)" tail))
                          "\n\nFull log: " sim-log)))))))
          (lambda (key . args)
            (schematic-error-dialog
             (string-append "Simulation failed:\n"
                            (format #f "~A ~A" key args))
             #:secondary-text
             "Check the lepton-schematic log for details.")))))))

(define (&wave-pqwave)
  (let* ((page (active-page))
         (filename (if page (page-filename page) #f)))
    (when filename
      (let* ((parts (pqwave-path-parts filename))
             (dir (car parts))
             (name (cdr parts))
             (sim-dir (string-append dir "/simulation"))
             (raw (string-append sim-dir "/" name ".raw")))
        (system* "sh" "-c"
          (string-append "pqwave \"" raw "\" --connect lepton --sch-path \""
                         filename "\" &"))))))

;; Append SPICE to the built-in Netlist menu.
(let ((menu-list (@@ (schematic menu) %main-menu-list)))
  (let ((netlist-entry (assoc "_Netlist" menu-list)))
    (when netlist-entry
      (set-cdr! netlist-entry
        (append (cdr netlist-entry)
                (list (list "2 SPICE" '&spice-netlist #f)))))))

;; Add Simulation and Wave menus between Netlist and Help.
(let* ((menu-list (@@ (schematic menu) %main-menu-list))
       (names (map car menu-list))
       (netlist-pos (list-index (lambda (n) (string=? n "_Netlist")) names))
       (help-pos (list-index (lambda (n) (string=? n "_Help")) names)))
  (when (and netlist-pos help-pos)
    (let* ((before (list-head menu-list (+ 1 netlist-pos)))
           (after (list-tail menu-list help-pos))
           (sim (list (cons "_Simulation"
                            (list (list "ngspice" '&sim-ngspice #f)))))
           (wave (list (cons "_Wave"
                             (list (list "pqwave" '&wave-pqwave #f)))))
           (new-list (append before sim wave after)))
      (set! (@@ (schematic menu) %main-menu-list) new-list))))
