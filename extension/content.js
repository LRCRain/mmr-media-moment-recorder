console.log("Review Machine Spy Loaded!");

const SERVER_URL = "http://localhost:19527/api/report";
let lastStatus = "";

function getMetadata() {
    const video = document.querySelector('video');
    if (!video) return null;

    // Title Selectors
    let title = document.title;
    const titleEl = document.querySelector('.video-title') || document.querySelector('#viewbox_report .tit');
    if (titleEl) title = titleEl.innerText;
    
    // Uploader Selectors
    let uploader = "Unknown";
    const uploaderEl = document.querySelector('.up-name') || document.querySelector('.user-name') || document.querySelector('.up-info .name');
    if (uploaderEl) uploader = uploaderEl.innerText.trim();

    return {
        url: window.location.href.split('?')[0], // Clean URL (remove tracking params)
        title: title,
        uploader: uploader,
        currentTime: video.currentTime,
        duration: video.duration,
        paused: video.paused
    };
}

function report(trigger) {
    const data = getMetadata();
    if (!data) return;

    data.trigger = trigger;
    
    // Optimization: Don't report heartbeat if paused and nothing changed
    if (trigger === 'heartbeat' && data.paused && lastStatus === 'paused') {
        return;
    }
    
    lastStatus = data.paused ? 'paused' : 'playing';

    fetch(SERVER_URL, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify(data)
    }).catch(err => {
        // Suppress errors to avoid console spam when server is down
        // console.error("Review Machine Error:", err)
    });
}

// Monitor Loop
setInterval(() => {
    report('heartbeat');
}, 1000); // 1s interval

// Events
function attachListeners() {
    const video = document.querySelector('video');
    if (video) {
        video.addEventListener('pause', () => report('pause'));
        video.addEventListener('play', () => report('play'));
        video.addEventListener('ended', () => report('ended'));
        console.log("Review Machine: Video listeners attached.");
    }
}

// Retry logic for SPA navigation
let currentUrl = location.href;
setInterval(() => {
    if (currentUrl !== location.href) {
        currentUrl = location.href;
        console.log("Review Machine: URL changed, re-attaching...");
        attachListeners();
    }
}, 2000);

// Initial attach
setTimeout(attachListeners, 2000);
