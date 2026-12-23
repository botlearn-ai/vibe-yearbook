// Fixed QR for https://course.botlearn.com.cn/?utm_source=yearbook_poster (byte mode, version 4-M).
const courseHome='https://course.botlearn.com.cn/?utm_source=yearbook_final';
// Draw whole pixels, with four white modules of quiet space on every side.
function drawCourseQR(ctx, ink, accent, fieldnotes = false, receipt = null) {
  const rows = [
    '111111100100101001000110001111111',
    '100000101010011010101010001000001',
    '101110101010010000100111101011101',
    '101110101111000001000100101011101',
    '101110100111010100111101001011101',
    '100000100010011011101010001000001',
    '111111101010101010101010101111111',
    '000000001010000000111010100000000',
    '100000101111010101010001011001110',
    '011001011010101101110011000011110',
    '110010101110100101001100110010110',
    '000000000100101110001011110111110',
    '101100101011011010010001001000001',
    '101100010010001011001111011101111',
    '111101100010000001001010011010110',
    '011110010110011100111010010101101',
    '101100111111101001110011010110001',
    '111111000111100100111001001001111',
    '001101100011001100111011011101101',
    '000111000101101010001000001011111',
    '011000101001011001010010010111011',
    '111011000110111011010011100111000',
    '101010110100000101001000000011110',
    '101001001100011100111000011001101',
    '110110111101010110001001111110110',
    '000000001000101110111001100010111',
    '111111100101100110000001101010100',
    '100000100110011100100011100011110',
    '101110100101000011000010111111011',
    '101110100100011110111101010111011',
    '101110100010111100110000010110011',
    '100000100101000010011010000111100',
    '111111101011010101011011111101010',
  ];
  const unit = receipt ? 5 : 7, size = receipt ? 222 : 296;
  // On the receipt, align the edge of the sticker (including the shadow) to the column.
  const x = receipt ? receipt.right - size - 14 : ctx.canvas.width - 107 - size;
  const y = receipt ? receipt.centerY - size / 2 : ctx.canvas.height - 81 - size;
  const box = (x, y, w, h, r, fill, stroke, width) => {
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, w, h, r);
    else ctx.rect(x, y, w, h);
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = width; ctx.stroke(); }
  };
  ctx.save();
  ctx.translate(x,y);
  // A record sleeve sticker or a double rule like the botanical print.
  if (receipt) {
    box(-2,-1,size+16,size+16,21,ink);
    box(-8,-8,size+16,size+16,21,'#fff',ink,4);
  } else {
    if (!fieldnotes) box(-3,-2,size+24,size+24,32,ink);
    box(-12,-12,size+24,size+24,fieldnotes?12:32,'#fff',ink,fieldnotes?3:6);
    if (fieldnotes) box(-3,-3,size+6,size+6,6,null,ink,1.5);
  }
  // Keep the data and finder patterns square even inside the rounded sticker.
  const start = Math.floor((size - rows.length * unit) / 2);
  ctx.fillStyle = ink;
  rows.forEach((row, i) => {
    for (let j = 0; j < row.length; j++) {
      if (row[j] === '1') ctx.fillRect(start+j*unit, start+i*unit, unit, unit);
    }
  });
  ctx.restore();

  // The Atlas receipt places its own invitation on the same grid as the totals.
  if (receipt) return;
  // Keep the invitation on the paper, outside the QR quiet zone.
  ctx.save();
  ctx.translate(96,ctx.canvas.height-213);
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.lineCap = ctx.lineJoin = 'round';
  const face = fieldnotes ? '"Songti SC","Noto Serif SC",serif' : 'Arial,sans-serif';
  ctx.font = 'bold 44px '+face;
  ctx.fillStyle=ink;
  ctx.fillText('做一本自己的',0,0);
  ctx.font='900 66px '+face;
  const title = 'AI 年度回忆录';
  const width = Math.min(362,ctx.measureText(title).width);
  ctx.fillStyle=fieldnotes?'#c5d2ad':'#ffda42';
  ctx.beginPath();
  ctx.moveTo(-7,91);
  ctx.quadraticCurveTo(width*.4,79,width+8,84);
  ctx.lineTo(width+3,110);
  ctx.quadraticCurveTo(width*.6,100,-12,117);
  ctx.fill();
  ctx.fillStyle = ink;
  ctx.fillText(title,0,70,width);
  ctx.strokeStyle=accent;
  ctx.lineWidth=fieldnotes?5:9;
  ctx.beginPath();
  ctx.moveTo(width+36,72);
  ctx.bezierCurveTo(516,98,569,-33,501,-16);
  ctx.bezierCurveTo(438,2,557,103,641,-9);
  ctx.moveTo(594,0);
  ctx.lineTo(642,-13);
  ctx.lineTo(640,33);
  ctx.stroke();
  ctx.restore();
}
