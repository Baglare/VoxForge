const text = decodeURIComponent(location.hash.slice(1));
if (text) document.getElementById("mesaj").textContent = text;
