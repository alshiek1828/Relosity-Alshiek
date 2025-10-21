// Main JavaScript for AI Learning System

// Global variables
let currentUser = null;
let isLoggedIn = false;

// Initialize the application
$(document).ready(function() {
    initializeApp();
    setupEventListeners();
    checkAuthStatus();
});

// Initialize application
function initializeApp() {
    // Add loading animation
    showLoadingAnimation();
    
    // Initialize tooltips
    $('[data-bs-toggle="tooltip"]').tooltip();
    
    // Initialize popovers
    $('[data-bs-toggle="popover"]').popover();
    
    // Setup auto-resize for textareas
    $('textarea').on('input', function() {
        autoResize(this);
    });
    
    // Setup smooth scrolling
    $('a[href^="#"]').on('click', function(e) {
        e.preventDefault();
        const target = $(this.getAttribute('href'));
        if (target.length) {
            $('html, body').animate({
                scrollTop: target.offset().top - 100
            }, 1000);
        }
    });
}

// Setup event listeners
function setupEventListeners() {
    // Login form
    $('#loginForm').on('submit', function(e) {
        e.preventDefault();
        handleLogin();
    });
    
    // Register form
    $('#registerForm').on('submit', function(e) {
        e.preventDefault();
        handleRegister();
    });
    
    // Search functionality
    $('#knowledgeSearch').on('input', function() {
        debounce(searchKnowledge, 300)();
    });
    
    // Confidence slider
    $('#knowledgeConfidence').on('input', function() {
        updateConfidenceDisplay();
    });
    
    // Keyboard shortcuts
    $(document).on('keydown', function(e) {
        // Ctrl/Cmd + K for search
        if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
            e.preventDefault();
            focusSearch();
        }
        
        // Escape to close modals
        if (e.key === 'Escape') {
            closeAllModals();
        }
    });
}

// Check authentication status
function checkAuthStatus() {
    fetch('/api/user')
        .then(response => {
            if (response.ok) {
                return response.json();
            }
            throw new Error('Not authenticated');
        })
        .then(user => {
            currentUser = user;
            isLoggedIn = true;
            updateUIForLoggedInUser();
        })
        .catch(error => {
            isLoggedIn = false;
            updateUIForLoggedOutUser();
        })
        .finally(() => {
            hideLoadingAnimation();
        });
}

// Update UI for logged in user
function updateUIForLoggedInUser() {
    // Update navigation
    $('.navbar-nav .nav-link[href*="login"]').parent().hide();
    $('.navbar-nav .nav-link[href*="register"]').parent().hide();
    $('.user-dropdown').show();
    
    // Update user info
    $('.user-name').text(currentUser.username);
    
    // Show admin features if applicable
    if (currentUser.is_admin) {
        $('.admin-features').show();
    }
}

// Update UI for logged out user
function updateUIForLoggedOutUser() {
    $('.navbar-nav .nav-link[href*="login"]').parent().show();
    $('.navbar-nav .nav-link[href*="register"]').parent().show();
    $('.user-dropdown').hide();
    $('.admin-features').hide();
}

// Handle login
function handleLogin() {
    const username = $('#loginUsername').val();
    const password = $('#loginPassword').val();
    
    if (!username || !password) {
        showAlert('يرجى ملء جميع الحقول', 'warning');
        return;
    }
    
    showLoading('جاري تسجيل الدخول...');
    
    fetch('/api/login', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({
            username: username,
            password: password
        })
    })
    .then(response => response.json())
    .then(data => {
        if (data.status === 'success') {
            currentUser = data;
            isLoggedIn = true;
            updateUIForLoggedInUser();
            hideModal('loginModal');
            showAlert('تم تسجيل الدخول بنجاح', 'success');
            
            // Redirect to chat if on homepage
            if (window.location.pathname === '/') {
                setTimeout(() => {
                    window.location.href = '/chat';
                }, 1000);
            }
        } else {
            showAlert(data.error || 'خطأ في تسجيل الدخول', 'error');
        }
    })
    .catch(error => {
        console.error('Login error:', error);
        showAlert('حدث خطأ في الاتصال', 'error');
    })
    .finally(() => {
        hideLoading();
    });
}

// Handle register
function handleRegister() {
    const username = $('#registerUsername').val();
    const email = $('#registerEmail').val();
    const password = $('#registerPassword').val();
    
    if (!username || !email || !password) {
        showAlert('يرجى ملء جميع الحقول', 'warning');
        return;
    }
    
    if (password.length < 6) {
        showAlert('كلمة المرور يجب أن تكون 6 أحرف على الأقل', 'warning');
        return;
    }
    
    showLoading('جاري إنشاء الحساب...');
    
    fetch('/api/register', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({
            username: username,
            email: email,
            password: password
        })
    })
    .then(response => response.json())
    .then(data => {
        if (data.status === 'success') {
            hideModal('registerModal');
            showAlert('تم إنشاء الحساب بنجاح', 'success');
            showLoginModal();
        } else {
            showAlert(data.error || 'خطأ في إنشاء الحساب', 'error');
        }
    })
    .catch(error => {
        console.error('Register error:', error);
        showAlert('حدث خطأ في الاتصال', 'error');
    })
    .finally(() => {
        hideLoading();
    });
}

// Handle logout
function logout() {
    if (!confirm('هل أنت متأكد من تسجيل الخروج؟')) {
        return;
    }
    
    showLoading('جاري تسجيل الخروج...');
    
    fetch('/api/logout')
        .then(response => response.json())
        .then(data => {
            currentUser = null;
            isLoggedIn = false;
            updateUIForLoggedOutUser();
            showAlert('تم تسجيل الخروج بنجاح', 'success');
            
            // Redirect to homepage
            if (window.location.pathname !== '/') {
                window.location.href = '/';
            }
        })
        .catch(error => {
            console.error('Logout error:', error);
            showAlert('حدث خطأ في تسجيل الخروج', 'error');
        })
        .finally(() => {
            hideLoading();
        });
}

// Show login modal
function showLoginModal() {
    hideModal('registerModal');
    showModal('loginModal');
}

// Show register modal
function showRegisterModal() {
    hideModal('loginModal');
    showModal('registerModal');
}

// Modal functions
function showModal(modalId) {
    const modal = new bootstrap.Modal(document.getElementById(modalId));
    modal.show();
}

function hideModal(modalId) {
    const modal = bootstrap.Modal.getInstance(document.getElementById(modalId));
    if (modal) {
        modal.hide();
    }
}

function closeAllModals() {
    $('.modal').each(function() {
        const modal = bootstrap.Modal.getInstance(this);
        if (modal) {
            modal.hide();
        }
    });
}

// Alert functions
function showAlert(message, type = 'info') {
    const alertClass = {
        'success': 'alert-success',
        'error': 'alert-danger',
        'warning': 'alert-warning',
        'info': 'alert-info'
    }[type] || 'alert-info';
    
    const alertHtml = `
        <div class="alert ${alertClass} alert-dismissible fade show position-fixed" 
             style="top: 20px; right: 20px; z-index: 9999; min-width: 300px;">
            ${message}
            <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
        </div>
    `;
    
    $('body').append(alertHtml);
    
    // Auto remove after 5 seconds
    setTimeout(() => {
        $('.alert').fadeOut(500, function() {
            $(this).remove();
        });
    }, 5000);
}

// Loading functions
function showLoading(message = 'جاري التحميل...') {
    const loadingHtml = `
        <div class="loading-overlay position-fixed w-100 h-100 d-flex align-items-center justify-content-center" 
             style="top: 0; left: 0; background: rgba(0,0,0,0.5); z-index: 9999;">
            <div class="text-center text-white">
                <div class="spinner-border mb-3" role="status">
                    <span class="visually-hidden">Loading...</span>
                </div>
                <div>${message}</div>
            </div>
        </div>
    `;
    
    $('body').append(loadingHtml);
}

function hideLoading() {
    $('.loading-overlay').remove();
}

function showLoadingAnimation() {
    $('body').addClass('loading');
}

function hideLoadingAnimation() {
    $('body').removeClass('loading');
}

// Utility functions
function autoResize(textarea) {
    textarea.style.height = 'auto';
    textarea.style.height = Math.min(textarea.scrollHeight, 120) + 'px';
}

function debounce(func, wait) {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
}

function focusSearch() {
    const searchInput = $('#knowledgeSearch');
    if (searchInput.length) {
        searchInput.focus();
    }
}

// Search functionality
function searchKnowledge() {
    const query = $('#knowledgeSearch').val().toLowerCase();
    if (!query) {
        loadKnowledge();
        return;
    }
    
    // Filter knowledge items
    $('.knowledge-item').each(function() {
        const question = $(this).find('.knowledge-question').text().toLowerCase();
        const answer = $(this).find('.knowledge-answer').text().toLowerCase();
        
        if (question.includes(query) || answer.includes(query)) {
            $(this).show().addClass('fade-in');
        } else {
            $(this).hide();
        }
    });
}

// Update confidence display
function updateConfidenceDisplay() {
    const value = $('#knowledgeConfidence').val();
    const percentage = Math.round(value * 100);
    $('#confidenceValue').text(percentage + '%');
}

// API helper functions
function apiCall(url, options = {}) {
    const defaultOptions = {
        headers: {
            'Content-Type': 'application/json',
        }
    };
    
    const finalOptions = { ...defaultOptions, ...options };
    
    return fetch(url, finalOptions)
        .then(response => {
            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }
            return response.json();
        });
}

// Error handling
window.addEventListener('error', function(e) {
    console.error('Global error:', e.error);
    showAlert('حدث خطأ غير متوقع', 'error');
});

// Unhandled promise rejection
window.addEventListener('unhandledrejection', function(e) {
    console.error('Unhandled promise rejection:', e.reason);
    showAlert('حدث خطأ في الاتصال', 'error');
});

// Performance monitoring
function measurePerformance(name, fn) {
    const start = performance.now();
    const result = fn();
    const end = performance.now();
    console.log(`${name} took ${end - start} milliseconds`);
    return result;
}

// Local storage helpers
function saveToLocalStorage(key, data) {
    try {
        localStorage.setItem(key, JSON.stringify(data));
    } catch (e) {
        console.error('Error saving to localStorage:', e);
    }
}

function loadFromLocalStorage(key, defaultValue = null) {
    try {
        const item = localStorage.getItem(key);
        return item ? JSON.parse(item) : defaultValue;
    } catch (e) {
        console.error('Error loading from localStorage:', e);
        return defaultValue;
    }
}

// Theme switching (for future dark mode)
function toggleTheme() {
    const currentTheme = loadFromLocalStorage('theme', 'light');
    const newTheme = currentTheme === 'light' ? 'dark' : 'light';
    
    $('body').removeClass(`theme-${currentTheme}`).addClass(`theme-${newTheme}`);
    saveToLocalStorage('theme', newTheme);
    
    showAlert(`تم التبديل إلى الوضع ${newTheme === 'dark' ? 'الداكن' : 'الفاتح'}`, 'info');
}

// API Key management functions
function copyApiKey(apiKey, elementId) {
    navigator.clipboard.writeText(apiKey).then(() => {
        const element = document.getElementById(elementId);
        if (element) {
            element.classList.add('copied');
            setTimeout(() => {
                element.classList.remove('copied');
            }, 2000);
        }
        showAlert('تم نسخ مفتاح API', 'success');
    }).catch(err => {
        console.error('Failed to copy: ', err);
        showAlert('فشل في نسخ المفتاح', 'error');
    });
}

function showApiDocs() {
    window.location.href = '/api-docs';
}

// Export functions for global use
window.AIApp = {
    showLoginModal,
    showRegisterModal,
    logout,
    showAlert,
    showLoading,
    hideLoading,
    apiCall,
    toggleTheme,
    copyApiKey,
    showApiDocs
};