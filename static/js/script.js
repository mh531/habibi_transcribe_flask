document.addEventListener('DOMContentLoaded', () => {
    // --- DOM Element Selections ---
    const configSection = document.getElementById('config-section');
    const inputSection = document.getElementById('input-section');
    const processingSection = document.getElementById('processing-section');
    const resultsSection = document.getElementById('results-section');

    // ADDED: New section for the start button
    const startProcessSection = document.getElementById('start-process-section');
    const startTranscribeBtn = document.getElementById('start-transcribe-btn');

    // Config Elements
    const languageSelect = document.getElementById('language');
    const speakersSelect = document.getElementById('speakers');
    const topicInput = document.getElementById('topic');

    // File Upload Elements
    const dropZone = document.getElementById('drop-zone');
    const browseBtn = document.getElementById('browse-btn');
    const fileInput = document.getElementById('file-input');
    const fileNameDisplay = document.getElementById('file-name-display');

    // Recording Elements
    const recordBtn = document.getElementById('record-btn');
    const stopBtn = document.getElementById('stop-btn');
    const timerDisplay = document.getElementById('timer-display');
    const audioPlayback = document.getElementById('audio-playback');

    // Results Elements
    const transcriptionOutput = document.getElementById('transcription-output');
    const copyBtn = document.getElementById('copy-btn');
    const resetBtn = document.getElementById('reset-btn');

    // --- State Management ---
    let mediaRecorder;
    let audioChunks = [];
    let timerInterval;
    let seconds = 0;

    // ADDED: Variable to hold the audio file (from upload or recording)
    let audioSourceFile = null;

    // --- File Upload Logic ---
    browseBtn.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', () => {
        if (fileInput.files.length > 0) handleFile(fileInput.files[0]);
    });
    dropZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropZone.classList.add('drag-over');
    });
    dropZone.addEventListener('dragleave', () => dropZone.classList.remove('drag-over'));
    dropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropZone.classList.remove('drag-over');
        if (e.dataTransfer.files.length > 0) {
            fileInput.files = e.dataTransfer.files;
            handleFile(e.dataTransfer.files[0]);
        }
    });

    function handleFile(file) {
        fileNameDisplay.textContent = `فایل انتخاب شده: ${file.name}`;

        // MODIFIED: Instead of starting process, store the file and show the start button
        audioSourceFile = file;
        showStartButton();
    }

    // --- Recording Logic ---
    recordBtn.addEventListener('click', startRecording);
    stopBtn.addEventListener('click', stopRecording);

    async function startRecording() {
        try {
            const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            mediaRecorder = new MediaRecorder(stream, { mimeType: 'audio/webm' });

            mediaRecorder.ondataavailable = (e) => {
                if (e.data.size > 0) audioChunks.push(e.data);
            };

            mediaRecorder.onstop = () => {
                const audioBlob = new Blob(audioChunks, { type: 'audio/webm' });
                const audioUrl = URL.createObjectURL(audioBlob);
                audioPlayback.src = audioUrl;
                audioPlayback.style.display = 'block';
                audioChunks = [];

                const recordedFile = new File([audioBlob], "live_recording.webm", { type: 'audio/webm' });

                // MODIFIED: Instead of starting process, store the file and show the start button
                audioSourceFile = recordedFile;
                showStartButton();
            };

            mediaRecorder.start();
            updateRecordingUI(true);
            startTimer();
        } catch (error) {
            console.error("خطا در دسترسی به میکروفون:", error);
            alert("امکان دسترسی به میکروفون وجود ندارد. لطفاً از اعطای مجوز اطمینان حاصل کنید.");
        }
    }

    function stopRecording() {
        if (mediaRecorder && mediaRecorder.state === 'recording') mediaRecorder.stop();
        updateRecordingUI(false);
        stopTimer();
    }

    // ADDED: Event listener for the new "Start Transcription" button
    startTranscribeBtn.addEventListener('click', () => {
        if (audioSourceFile) {
            startProcessSection.classList.add('hidden'); // Hide the start button
            processAudio(audioSourceFile);
        } else {
            console.error("No audio source file to process.");
        }
    });


    // --- Core Transcription Logic ---
    async function processAudio(audioFile) {





        async function processAudio(audioFile) {
            // ... same as before up to the fetch call ...
            try {
                const response = await fetch('/transcribe', {
                    method: 'POST',
                    body: formData,
                });

                const result = await response.json();

                processingSection.classList.add('hidden');
                resultsSection.classList.remove('hidden');

                // MODIFIED: Check response.ok AND specific status codes
                if (response.ok) {
                    transcriptionOutput.innerHTML = `<p>${result.transcription}</p>`;
                    // ADDED: Reload the page to show updated usage bar
                    // Use a short delay to allow the user to see the result first
                    setTimeout(() => {
                        window.location.reload();
                    }, 5000);
                } else {
                    // Handle specific errors like usage limit exceeded (403)
                    transcriptionOutput.innerHTML = `<p style="color: #d0021b;"><strong>خطا:</strong> ${result.error}</p>`;
                }

            } catch (error) {
                // ... same error handling as before ...
            }
        }

        // 1. Switch to the processing UI
        configSection.classList.add('hidden');
        inputSection.classList.add('hidden');
        processingSection.classList.remove('hidden');

        // 2. Prepare data for sending
        const formData = new FormData();
        formData.append('audio_file', audioFile);
        formData.append('language', languageSelect.value);
        formData.append('speakers', speakersSelect.value);
        formData.append('topic', topicInput.value);

        try {
            // 3. Send data to the Flask backend
            const response = await fetch('/transcribe', {
                method: 'POST',
                body: formData,
            });

            const result = await response.json();

            // 4. Display the results
            processingSection.classList.add('hidden');
            resultsSection.classList.remove('hidden');

            if (response.ok) {
                transcriptionOutput.innerHTML = `<p>${result.transcription}</p>`;
            } else {
                transcriptionOutput.innerHTML = `<p style="color: red;"><strong>خطا:</strong> ${result.error}</p>`;
            }

        } catch (error) {
            processingSection.classList.add('hidden');
            resultsSection.classList.remove('hidden');
            transcriptionOutput.innerHTML = `<p style="color: red;"><strong>درخواست ناموفق بود:</strong> ${error.message}</p>`;
            console.error('Fetch error:', error);
        }
    }


    // --- UI Helpers & Reset Logic ---

    // ADDED: Function to display and enable the start button
    function showStartButton() {
        startProcessSection.classList.remove('hidden');
        startTranscribeBtn.disabled = false;
    }

    function updateRecordingUI(isRecording) {
        recordBtn.disabled = isRecording;
        stopBtn.disabled = !isRecording;
    }

    function startTimer() {
        seconds = 0;
        timerDisplay.textContent = '۰۰:۰۰';
        timerInterval = setInterval(() => {
            seconds++;
            const mins = Math.floor(seconds / 60).toString().padStart(2, '۰');
            const secs = (seconds % 60).toString().padStart(2, '۰');
            timerDisplay.textContent = `${mins}:${secs}`;
        }, 1000);
    }

    function stopTimer() {
        clearInterval(timerInterval);
    }

    copyBtn.addEventListener('click', () => {
        const textToCopy = transcriptionOutput.querySelector('p')?.innerText || '';
        if (!textToCopy) return;
        navigator.clipboard.writeText(textToCopy).then(() => {
            copyBtn.textContent = 'کپی شد!';
            setTimeout(() => { copyBtn.textContent = 'کپی متن'; }, 2000);
        }).catch(err => console.error('Failed to copy: ', err));
    });

    resetBtn.addEventListener('click', () => {
        // Hide all dynamic sections
        resultsSection.classList.add('hidden');
        startProcessSection.classList.add('hidden'); // MODIFIED: Hide start button on reset

        // Show initial sections
        configSection.classList.remove('hidden');
        inputSection.classList.remove('hidden');

        // Reset state
        fileInput.value = '';
        fileNameDisplay.textContent = '';
        audioPlayback.src = '';
        audioPlayback.style.display = 'none';
        timerDisplay.textContent = '۰۰:۰۰';
        transcriptionOutput.innerHTML = '<p>متن رونویسی شده شما در اینجا نمایش داده خواهد شد.</p>';

        // MODIFIED: Reset the audio source and disable the start button
        audioSourceFile = null;
        startTranscribeBtn.disabled = true;
    });
});