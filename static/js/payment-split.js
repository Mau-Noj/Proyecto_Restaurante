    function calculateEqualSplit() {
        const container = document.getElementById('split-calculator');
        const total = Number(container.dataset.total.replace(',', '.'));
        const count = parseInt(document.getElementById('split-people-count').value, 10);
        const suggestions = document.getElementById('split-suggestions');
        suggestions.innerHTML = '';
        if (!Number.isInteger(count) || count < 2 || count > 100 || !total) return;

        const totalCents = Math.round(total * 100);
        const baseCents = Math.floor(totalCents / count);
        let remainder = totalCents - baseCents * count;

        for (let i = 1; i <= count; i++) {
            let cents = baseCents;
            if (remainder > 0) {
                cents += 1;
                remainder -= 1;
            }
            const amount = (cents / 100).toFixed(2);
            const label = `Persona ${i}`;

            const row = document.createElement('div');
            row.className = 'flex items-center justify-between px-3 py-2 rounded-xl bg-black/30 border border-white/10';
            row.innerHTML = '<span class="text-gray-300 text-sm">' + label + '</span>' +
                '<div class="flex items-center gap-3">' +
                '<span class="text-white text-sm font-label-md">Q' + amount + '</span>' +
                '<button type="button" class="text-xs text-neon-cyan hover:underline">Usar</button>' +
                '</div>';
            row.querySelector('button').addEventListener('click', () => {
                document.getElementById('id_label').value = label;
                document.getElementById('id_amount').value = amount;
                document.getElementById('id_amount').scrollIntoView({ behavior: 'smooth', block: 'center' });
            });
            suggestions.appendChild(row);
        }
    }
