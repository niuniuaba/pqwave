;; pqwave menu additions for lepton-schematic.
;; Load via user gschemrc: add (load "/path/to/menu-additions.scm") to
;;   ~/.config/lepton-eda/gschemrc
;; VERSION: 9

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

;; ngspice batch mode ignores ``plot`` and does not fill ``-r`` from
;; control-block analyses.  Add a ``write '<raw>' all`` so the requested
;; raw is produced.  Single quotes are required: ngspice treats double
;; quotes literally in ``write``.
(define (pqwave-inject-write netlist raw)
  (let ((command (string-append "  write '" (string-delete #\' raw) "' all\n")))
    (if (string-contains netlist command)
        netlist
        (let ((endc (pqwave-last-index netlist ".endc")))
          (if (and endc (string-contains netlist ".control"))
              ;; Inline control block: write after its commands.
              (string-append (substring netlist 0 endc)
                             command
                             (substring netlist endc))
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
                    (string-append netlist block))))))))

(define (&spice-netlist)
  (let* ((page (active-page))
         (filename (if page (page-filename page) #f)))
    (when filename
      (let* ((parts (pqwave-path-parts filename))
             (dir (car parts))
             (name (cdr parts))
             (sim-dir (string-append dir "/simulation"))
             (cir (string-append sim-dir "/" name ".cir")))
        (system* "mkdir" "-p" sim-dir)
        (catch #t
          (lambda ()
            (pqwave-with-cwd
             dir
             (lambda ()
               (system* "lepton-netlist" "-g" "spice-sdb" "-o" cir filename)))
            (schematic-message-dialog
             (string-append "SPICE netlist written:\n" cir)))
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
             (raw (string-append sim-dir "/" name ".raw")))
        (system* "mkdir" "-p" sim-dir)
        (catch #t
          (lambda ()
            ;; Run from the schematic dir so .INCLUDE ./Simulation.cmd
            ;; resolves, and add an explicit write of the current plot
            ;; (batch ngspice ignores the control block's ``plot``).
            (let ((status
                   (pqwave-with-cwd
                    dir
                    (lambda ()
                      (system* "lepton-netlist" "-g" "spice-sdb" "-o" cir filename)
                      (pqwave-write-file
                       cir
                       (pqwave-inject-write (pqwave-read-file cir) raw))
                      (when (file-exists? raw) (delete-file raw))
                      (system* "ngspice" "-b" cir)))))
              (if (and status (= status 0)
                       (file-exists? raw)
                       (> (stat:size (stat raw)) 0))
                  (schematic-message-dialog
                   (string-append "Simulation complete:\n" raw))
                  (schematic-error-dialog
                   (string-append "Simulation produced no raw file:\n" raw)
                   #:secondary-text
                   "ngspice exited without data. Check the terminal for errors."))))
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
