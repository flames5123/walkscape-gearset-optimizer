/**
 * SkillSection component
 * 
 * Displays skills organized by category (Gathering, Artisan, Utility)
 * with editable level inputs, plus Achievement Points and Currency.
 * 
 * Features:
 * - Three skill categories with level totals
 * - Individual skill rows with icons and editable levels
 * - Draggable border ring to adjust XP within current level
 * - Input validation (1-99 for skills)
 * - AP and Currency rows with editable fields
 * - State updates on value changes
 * - User overrides persist across reloads
 */

import CollapsibleSection from './collapsible.js';
import store from '../state.js';

class SkillSection extends CollapsibleSection {
    /**
     * Create a Skills & AP section
     * @param {HTMLElement|string} element - Container element
     * @param {Object} props - Component properties
     * @param {Array} props.skills - Array of skill definitions from API
     * @param {Object} props.byCategory - Skills grouped by category
     */
    constructor(element, { skills, byCategory }) {
        // Initialize with collapsible section properties
        super(element, {
            title: 'Skills & AP',
            icon: '/assets/icons/text/general_icons/skills.svg',
            count: '',
            defaultExpanded: true
        });

        // Set properties after super() call
        this.skills = skills || [];
        this.byCategory = byCategory || { Gathering: [], Artisan: [], Utility: [] };

        // Subscribe to character state changes
        // Use a lightweight update that only changes totals, not full re-render
        this.subscribe('character', () => this.updateTotals());

        // Do a full render now that properties are set
        this.render();
        this.attachEvents();
    }

    /**
     * Update input values and category totals (called when character data changes)
     */
    updateTotals() {
        const character = store.state.character || {};
        const overrides = store.state.ui.user_overrides || {};

        // Use overrides if they exist, otherwise fall back to character data
        // Check for undefined specifically (not falsy, since 0 is valid)
        const getSkillLevel = (skillId) => {
            if (overrides.skills && overrides.skills[skillId] !== undefined) {
                return overrides.skills[skillId];
            }
            return character.skills?.[skillId] || 1;
        };

        const achievementPoints = overrides.achievement_points !== undefined
            ? overrides.achievement_points
            : (character.achievement_points || 0);

        const coins = overrides.coins !== undefined
            ? overrides.coins
            : (character.coins || 0);

        // Update skill input values
        this.$element.find('.skill-level-input[data-skill]').each((i, input) => {
            const $input = $(input);
            const skillId = $input.data('skill');
            const level = getSkillLevel(skillId);
            $input.val(level);
        });

        // Update AP input
        this.$element.find('.ap-input').val(achievementPoints);

        // Update character level input + progress ring
        const characterLevel = this.getCharacterLevel();
        this.$element.find('.character-level-input').val(characterLevel);
        this.$element.find('.skill-row[data-field="character_level"]')
            .css('--progress', `${this.getCharacterProgressPercent(characterLevel)}%`);

        // Update currency input
        this.$element.find('.currency-input').val(coins);

        // Update category totals
        ['Gathering', 'Artisan', 'Utility'].forEach(category => {
            const totals = this.calculateCategoryTotals(category);
            const $categoryTotal = this.$element.find(`.skill-category[data-category="${category.toLowerCase()}"] .current-total`);
            if ($categoryTotal.length > 0) {
                $categoryTotal.text(totals.current);
            }
        });
    }

    /**
     * Calculate total levels for a category
     * @param {string} category - Category name (Gathering, Artisan, Utility)
     * @returns {Object} Object with current and max totals
     */
    calculateCategoryTotals(category) {
        const skills = this.byCategory[category] || [];
        const character = store.state.character || {};
        const overrides = store.state.ui.user_overrides || {};

        let currentTotal = 0;
        let maxTotal = skills.length * 99;

        skills.forEach(skill => {
            // Use override if it exists, otherwise fall back to character data
            let level;
            if (overrides.skills && overrides.skills[skill.id] !== undefined) {
                level = overrides.skills[skill.id];
            } else {
                level = character.skills?.[skill.id] || 1;
            }
            currentTotal += level;
        });

        return { current: currentTotal, max: maxTotal };
    }

    /**
     * Current displayed character level (1-99), derived from total steps.
     * @returns {number}
     */
    getCharacterLevel() {
        const character = store.state.character || {};
        const level = (typeof window.calculateCharacterLevel === 'function')
            ? window.calculateCharacterLevel(character)
            : 1;
        return Math.max(1, Math.min(99, level));
    }

    /**
     * Effective total steps (override if set, else imported character steps).
     * @returns {number}
     */
    getCharacterSteps() {
        const character = store.state.character || {};
        const overrides = store.state.ui.user_overrides || {};
        return (overrides.steps !== undefined && overrides.steps !== null)
            ? overrides.steps
            : (character.steps || 0);
    }

    /**
     * Progress ring percentage for the character pill — how far total steps
     * sit between the current level's floor and the next level's floor.
     * @param {number} level - Current character level (1-99)
     * @returns {number} 0-100
     */
    getCharacterProgressPercent(level) {
        if (level >= 99 || typeof window.characterStepsForLevel !== 'function') return 100;
        const steps = this.getCharacterSteps();
        const base = window.characterStepsForLevel(level);
        const next = window.characterStepsForLevel(level + 1);
        if (next <= base) return 0;
        const pct = ((steps - base) / (next - base)) * 100;
        return Math.max(0, Math.min(100, pct));
    }

    /**
     * Set the character's total steps — writes a persistent override and
     * mirrors it onto the live character so the whole UI's character level
     * updates immediately. Mirrors how skill level writes skills_xp.
     * @param {number} steps
     */
    setCharacterSteps(steps) {
        const value = Math.max(0, Math.floor(steps));
        store.update('ui.user_overrides.steps', value);
        if (!store.state.character) store.state.character = {};
        store.state.character.steps = value;
        store._notifySubscribers('character');
    }

    /**
     * Render the content inside the collapsible section
     * @returns {string} HTML string for content area
     */
    renderContent() {
        // Defensive check - if byCategory isn't set yet, return empty
        // This can happen during initial construction before properties are set
        if (!this.byCategory) {
            return '<div class="skill-section-content">Loading...</div>';
        }

        const character = store.state.character || {};
        const overrides = store.state.ui.user_overrides || {};

        // Helper to get skill level with proper fallback
        const getSkillLevel = (skillId) => {
            if (overrides.skills && overrides.skills[skillId] !== undefined) {
                return overrides.skills[skillId];
            }
            return character.skills?.[skillId] || 1;
        };

        const achievementPoints = overrides.achievement_points !== undefined
            ? overrides.achievement_points
            : (character.achievement_points || 0);

        const coins = overrides.coins !== undefined
            ? overrides.coins
            : (character.coins || 0);

        let html = '<div class="skill-section-content">';

        // Render each category
        ['Gathering', 'Artisan', 'Utility'].forEach(category => {
            const skills = this.byCategory[category] || [];
            if (skills.length === 0) return;

            const totals = this.calculateCategoryTotals(category);

            html += `
                <div class="skill-category" data-category="${category.toLowerCase()}">
                    <div class="skill-category-header">
                        <img src="/assets/icons/text/skill_types/${category.toLowerCase()}.svg" 
                             class="category-icon" 
                             alt="${category}"
                             onerror="this.style.display='none'">
                        <div class="category-info">
                            <span class="category-name">${category}</span>
                            <span class="category-total"><span class="current-total">${totals.current}</span> / ${totals.max}</span>
                        </div>
                    </div>
                    <div class="skill-category-content">
            `;

            // Render individual skills
            skills.forEach(skill => {
                const level = getSkillLevel(skill.id);
                html += this.renderSkillRow(skill, level);
            });

            html += `
                    </div>
                </div>
            `;
        });

        // Character row — character level (sets total steps) + Achievement Points
        const characterLevel = this.getCharacterLevel();
        const characterProgress = this.getCharacterProgressPercent(characterLevel);
        html += `
            <div class="skill-category" data-category="special">
                <div class="skill-category-header">
                    <div class="category-info">
                        <span class="category-name">Character</span>
                    </div>
                </div>
                <div class="skill-category-content skill-category-content-centered">
                    <div class="skill-row special-row character-row" data-field="character_level" style="--progress: ${characterProgress}%;">
                        <img src="/assets/icons/text/general_icons/character.svg" 
                             class="skill-icon" 
                             alt="Character Level"
                             title="Character Level (sets total steps)"
                             onerror="this.style.display='none'">
                        <input type="number" 
                               class="skill-level-input character-level-input" 
                               value="${characterLevel}" 
                               min="1" 
                               max="99"
                               step="1"
                               data-field="character_level">
                    </div>
                    <div class="skill-row special-row" data-field="achievement_points">
                        <img src="/assets/icons/text/general_icons/achievement_points.svg" 
                             class="skill-icon" 
                             alt="Achievement Points"
                             onerror="this.style.display='none'">
                        <input type="number" 
                               class="skill-level-input ap-input" 
                               value="${achievementPoints}" 
                               min="0" 
                               max="999"
                               step="1"
                               data-field="achievement_points">
                    </div>
                </div>
            </div>
        `;

        // Currency row
        html += `
            <div class="skill-category" data-category="special">
                <div class="skill-category-header">
                    <div class="category-info">
                        <span class="category-name">Coins</span>
                    </div>
                </div>
                <div class="skill-category-content skill-category-content-centered">
                    <div class="skill-row special-row" data-field="coins">
                        <img src="/assets/icons/items/coins.svg" 
                             class="skill-icon" 
                             alt="Coins"
                             onerror="this.style.display='none'">
                        <input type="number" 
                               class="skill-level-input currency-input" 
                               value="${coins}" 
                               min="0" 
                               max="999999999"
                               step="1"
                               data-field="coins">
                    </div>
                    <div class="skill-row inventory-value-row">
                        <img src="/assets/icons/items/equipment/greedy_piggy_bank.svg" 
                             class="skill-icon" 
                             alt="Value of all items"
                             onerror="this.style.display='none'">
                        <span class="inventory-value-label" title="Value of all items">${(character.inventory_value || 0).toLocaleString()}</span>
                    </div>
                </div>
            </div>
        `;

        html += '</div>';

        return html;
    }

    /**
     * Render a single skill row
     * @param {Object} skill - Skill definition
     * @param {number} level - Current skill level
     * @returns {string} HTML string for skill row
     */
    renderSkillRow(skill, level) {
        const character = store.state.character || {};
        const overrides = store.state.ui.user_overrides || {};

        // Use XP override if available, otherwise fall back to character data
        const skillXpOverrides = overrides.skills_xp || {};
        const characterXp = character.skills_xp || {};
        const skillXp = skillXpOverrides[skill.id] !== undefined ? skillXpOverrides[skill.id] : characterXp[skill.id];

        // Calculate progress percentage within current level
        let progressPercent = 0;

        if (level < 99 && skillXp) {
            const currentXp = skillXp;

            // XP table from walkscape_constants.py
            const LEVEL_XP = [
                0, 83, 174, 276, 388, 512, 650, 801, 969,
                1154, 1358, 1584, 1833, 2107, 2411, 2746, 3115, 3523, 3973,
                4470, 5018, 5624, 6291, 7028, 7842, 8740, 9730, 10824, 12031,
                13363, 14833, 16456, 18247, 20224, 22406, 24815, 27473, 30408, 33648,
                37224, 41171, 45529, 50339, 55649, 61512, 67983, 75127, 83014, 91721,
                101333, 111945, 123660, 136594, 150872, 166636, 184040, 203254, 224466, 247886,
                273742, 302288, 333804, 368599, 407015, 449428, 496254, 547953, 605032, 668051,
                737627, 814445, 899257, 992895, 1096278, 1210421, 1336443, 1475581, 1629200, 1798808,
                1986068, 2192818, 2421087, 2673114, 2951373, 3258594, 3597792, 3972294, 4385776, 4842295,
                5346332, 5902831, 6517253, 7195629, 7944614, 8771558, 9684577, 10692629, 11805606, 13034431
            ];

            const currentLevelXp = LEVEL_XP[level - 1];
            const nextLevelXp = LEVEL_XP[level];
            const xpIntoLevel = currentXp - currentLevelXp;
            const xpNeededForLevel = nextLevelXp - currentLevelXp;

            progressPercent = (xpIntoLevel / xpNeededForLevel) * 100;
            progressPercent = Math.max(0, Math.min(100, progressPercent)); // Clamp 0-100
        } else if (level >= 99) {
            progressPercent = 100; // Max level shows full ring
        }

        // Emoji fallbacks for skills without SVG icons
        const SKILL_EMOJI_FALLBACK = {};

        const emoji = SKILL_EMOJI_FALLBACK[skill.id];
        const iconHtml = emoji
            ? `<span class="skill-icon skill-icon-emoji" title="${skill.display_name}">${emoji}</span>`
            : `<img src="/assets/icons/text/skill_icons/${skill.id}.svg" 
                     class="skill-icon" 
                     alt="${skill.display_name}"
                     title="${skill.display_name}"
                     onerror="this.style.display='none'">`;

        return `
            <div class="skill-row" data-skill="${skill.id}" style="--progress: ${progressPercent}%;">
                ${iconHtml}
                <input type="number" 
                       class="skill-level-input" 
                       value="${level}" 
                       min="1" 
                       max="99"
                       step="1"
                       data-skill="${skill.id}">
            </div>
        `;
    }

    /**
     * Attach jQuery event handlers
     */
    attachEvents() {
        console.log('SkillSection: attachEvents called');

        // Call parent to handle collapsible header
        super.attachEvents();

        // Handle skill level changes - store as user override
        this.$element.on('change', '.skill-level-input[data-skill]', (e) => {
            console.log('Skill input change event fired!');
            const $input = $(e.target);
            const skillId = $input.data('skill');
            let value = parseInt($input.val(), 10);

            // Validate skill level (1-99)
            if (isNaN(value) || value < 1) {
                value = 1;
                $input.val(1);
            } else if (value > 99) {
                value = 99;
                $input.val(99);
            }

            // XP table
            const LEVEL_XP = [
                0, 83, 174, 276, 388, 512, 650, 801, 969,
                1154, 1358, 1584, 1833, 2107, 2411, 2746, 3115, 3523, 3973,
                4470, 5018, 5624, 6291, 7028, 7842, 8740, 9730, 10824, 12031,
                13363, 14833, 16456, 18247, 20224, 22406, 24815, 27473, 30408, 33648,
                37224, 41171, 45529, 50339, 55649, 61512, 67983, 75127, 83014, 91721,
                101333, 111945, 123660, 136594, 150872, 166636, 184040, 203254, 224466, 247886,
                273742, 302288, 333804, 368599, 407015, 449428, 496254, 547953, 605032, 668051,
                737627, 814445, 899257, 992895, 1096278, 1210421, 1336443, 1475581, 1629200, 1798808,
                1986068, 2192818, 2421087, 2673114, 2951373, 3258594, 3597792, 3972294, 4385776, 4842295,
                5346332, 5902831, 6517253, 7195629, 7944614, 8771558, 9684577, 10692629, 11805606, 13034431
            ];

            // Set XP to minimum for this level
            const minXpForLevel = LEVEL_XP[value - 1];

            console.log(`Skill level changed: ${skillId} = ${value}, setting XP to ${minXpForLevel}`);

            // Store both level and XP as user overrides
            store.update(`ui.user_overrides.skills.${skillId}`, value);
            store.update(`ui.user_overrides.skills_xp.${skillId}`, minXpForLevel);

            console.log('After update, store.state.ui.user_overrides:', store.state.ui.user_overrides);

            // Update visual progress ring to 0% (start of level)
            const $row = $input.closest('.skill-row');
            $row.css('--progress', '0%');
        });

        // Handle AP changes - store as user override
        this.$element.on('change', '.ap-input', (e) => {
            const $input = $(e.target);
            let value = parseInt($input.val(), 10);

            // Validate AP (0-999)
            if (isNaN(value) || value < 0) {
                value = 0;
                $input.val(0);
            } else if (value > 999) {
                value = 999;
                $input.val(999);
            }

            // Store as user override in ui_config
            store.update('ui.user_overrides.achievement_points', value);
        });

        // Handle character level changes - set total steps to the level floor
        // (same idea as a skill level setting skills_xp to its minimum).
        this.$element.on('change', '.character-level-input', (e) => {
            const $input = $(e.target);
            let value = parseInt($input.val(), 10);

            // Validate (1-99)
            if (isNaN(value) || value < 1) {
                value = 1;
            } else if (value > 99) {
                value = 99;
            }
            $input.val(value);

            const steps = (typeof window.characterStepsForLevel === 'function')
                ? window.characterStepsForLevel(value)
                : 0;
            this.setCharacterSteps(steps);

            // Ring resets to the start of the level
            $input.closest('.skill-row').css('--progress', value >= 99 ? '100%' : '0%');
        });

        // Draggable progress ring on the character pill — scrub total steps
        // within the current level, the same circular drag the skill rings
        // once used, scoped to this one pill (never the number input).
        this.attachCharacterDragHandler();

        // Handle currency changes - store as user override
        this.$element.on('change', '.currency-input', (e) => {
            const $input = $(e.target);
            let value = parseInt($input.val(), 10);

            // Validate currency (0-999999999)
            if (isNaN(value) || value < 0) {
                value = 0;
                $input.val(0);
            } else if (value > 999999999) {
                value = 999999999;
                $input.val(999999999);
            }

            // Store as user override in ui_config
            store.update('ui.user_overrides.coins', value);
        });

        // Handle input validation on blur (when user leaves field)
        this.$element.on('blur', '.skill-level-input', (e) => {
            const $input = $(e.target);
            const skillId = $input.data('skill');
            const field = $input.data('field');
            let value = parseInt($input.val(), 10);

            if (skillId) {
                // Skill level validation
                if (isNaN(value) || value < 1) {
                    value = 1;
                } else if (value > 99) {
                    value = 99;
                }
                $input.val(value);
            } else if (field === 'achievement_points') {
                // AP validation
                if (isNaN(value) || value < 0) {
                    value = 0;
                } else if (value > 999) {
                    value = 999;
                }
                $input.val(value);
            } else if (field === 'coins') {
                // Currency validation
                if (isNaN(value) || value < 0) {
                    value = 0;
                } else if (value > 999999999) {
                    value = 999999999;
                }
                $input.val(value);
            }
        });
    }

    /**
     * Circular drag on the character pill ring to scrub total steps within the
     * current level. Stays inside [levelFloor, nextLevelFloor), so dragging
     * never changes the level number (use the input for that) — matching the
     * old skill-ring drag, but scoped to this single pill.
     */
    attachCharacterDragHandler() {
        this.$element.on('mousedown', '.skill-row[data-field="character_level"]', (e) => {
            // Ignore clicks on the number input itself
            if ($(e.target).is('input')) return;
            if (typeof window.characterStepsForLevel !== 'function') return;

            e.preventDefault();

            const $row = $(e.currentTarget);
            const level = this.getCharacterLevel();
            if (level >= 99) return; // ring is full; nothing to scrub

            const base = window.characterStepsForLevel(level);
            const next = window.characterStepsForLevel(level + 1);
            const range = next - base;
            if (range <= 0) return;

            let currentSteps = Math.max(base, Math.min(next - 1, this.getCharacterSteps()));

            const rect = $row[0].getBoundingClientRect();
            const centerX = rect.left + rect.width / 2;
            const centerY = rect.top + rect.height / 2;
            let lastAngle = Math.atan2(e.clientY - centerY, e.clientX - centerX);

            const onMove = (ev) => {
                const angle = Math.atan2(ev.clientY - centerY, ev.clientX - centerX);
                let delta = angle - lastAngle;
                if (delta > Math.PI) delta -= 2 * Math.PI;
                else if (delta < -Math.PI) delta += 2 * Math.PI;

                const stepDelta = (delta / (2 * Math.PI)) * range;
                currentSteps = Math.max(base, Math.min(next - 1, currentSteps + stepDelta));

                const pct = ((currentSteps - base) / range) * 100;
                $row.css('--progress', `${Math.max(0, Math.min(100, pct))}%`);
                lastAngle = angle;
            };

            const onUp = () => {
                $(document).off('mousemove', onMove);
                $(document).off('mouseup', onUp);
                $row.css('cursor', '');
                this.setCharacterSteps(currentSteps);
            };

            $row.css('cursor', 'ew-resize');
            $(document).on('mousemove', onMove);
            $(document).on('mouseup', onUp);
        });
    }

}

export default SkillSection;
