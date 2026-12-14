import {chromium} from 'playwright-core'
const browser=await chromium.launch({executablePath:process.env.CHROME||'/usr/bin/chromium'})
try{
 for(const mode of ['all','eco','visible']){
  const page=await browser.newPage()
  page.setDefaultTimeout(30000)
  page.on('pageerror',console.error)
  await page.goto((process.env.BASE||'http://127.0.0.1:3000')+'/everyscreen.html?mode='+mode)
  const card=i=>page.locator('article').nth(i)
  const click=(i,selector)=>card(i).frameLocator('iframe').locator(selector).click()
  const check=(selector,value)=>page.waitForFunction(([selector,value,all])=>{
    const frames=[...document.querySelectorAll('iframe')]
    return frames.length>1 && (!all || frames.length===50) && frames.every(f=>f.contentDocument.querySelector(selector)?.textContent===value)
  },[selector,value,mode!=='visible'])
  await check('header button','Saved · 0')
  await click(1,'header button')
  await check('header button','Saved · 1')
  await click(0,'header button')
  await check('header button','Saved · 2')
  await card(49).scrollIntoViewIfNeeded()
  await card(49).frameLocator('iframe').getByText('Saved · 2').waitFor()
  console.log(mode,'mounted at bottom',await page.locator('iframe').count())
  await click(49,'header a')
  await check('h1','Study details')
  await card(1).scrollIntoViewIfNeeded()
  await click(1,'a')
  await check('h1','Color studies')
  console.log(mode,'round trip passed')
  await page.close()
 }
}finally{await browser.close()}
